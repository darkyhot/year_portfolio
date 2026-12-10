"""Рассчитать портфель в базе и сохранить отчёт с агрегированными числами."""

import gzip
import json
from base64 import b64encode
from datetime import date
from pathlib import Path
import re
from time import perf_counter


ROOT = Path(__file__).resolve().parent
REPORT_START = date(2024, 1, 1)
TENURE_START = REPORT_START.replace(year=REPORT_START.year - 2)
SOURCES = (
    'mis_data_payroll_m', 'uzp_dim_education_organization',
    'uzp_dim_enrollment_type', 'uzp_data_epk_consolidation', 'uzp_dim_type_inn_np_nfl',
)
STAGE_SQL = (ROOT / 'portfolio_month.sql').read_text(encoding='utf-8')
DEMOGRAPHICS_SOURCE = 'yva_etl_epk_campaign_daily_r_materialized'
DEMOGRAPHICS_SQL = (ROOT / 'portfolio_demographics.sql').read_text(encoding='utf-8')
RED_TABLE_SOURCE = 'fl_prom_v2_ssa'
YEAR_SQL = (ROOT / 'portfolio_year.sql').read_text(encoding='utf-8')
TEMPLATE = ROOT / 'output/portfolio-return-preview.html'
REPORT_COMPRESSION_THRESHOLD = 5_000_000
MONTH_STATS_SQL = '''
    select month_start, count(*) as snapshots, sum(people)::bigint as people, sum(fot_amt) as fot_amt
    from (
        select month_start, report_dt, count(epk_id) as people, sum(fot_amt) as fot_amt
        from portfolio_rows
        group by month_start, report_dt
    ) days
    group by month_start
    order by month_start
'''


def _next_month(month):
    return date(month.year + (month.month == 12), month.month % 12 + 1, 1)


def _quote_schema(schema, setting):
    if not isinstance(schema, str) or not schema.strip() or '\0' in schema:
        raise ValueError(f'Укажите имя схемы в {setting}')
    return '"' + schema.replace('"', '""') + '"'


def _check_balance(data, last_year):
    portfolio = {}
    for year, _, _, _, clients, _, profile in data['cells']:
        if sum(count for _, count in profile) != clients:
            raise ValueError(f'Число клиентов по признакам качества за {year} год не сходится')
        portfolio[year] = portfolio.get(year, 0) + clients
    for year in range(2025, last_year + 1):
        previous = current = 0
        for change_year, source, target, clients in data['changes']:
            if change_year == year:
                previous += clients if source is not None else 0
                current += clients if target is not None else 0
        if (previous, current) != (portfolio.get(year - 1, 0), portfolio.get(year, 0)):
            raise ValueError(f'Годовой баланс за {year} год не сходится')


def calculate(connection, through, progress=print, sql_timeout_min=120, *, schema, demographics_schema):
    """Загрузить весь период во временную таблицу и вернуть агрегаты."""
    last = date.fromisoformat(f'{through}-01')
    if last < REPORT_START:
        raise ValueError('Укажите последний закрытый месяц в формате ГГГГ-ММ начиная с 2024-01')
    if not isinstance(sql_timeout_min, int) or sql_timeout_min < 1:
        raise ValueError('Укажите таймаут SQL в целых минутах')
    quoted_schema = _quote_schema(schema, 'SCHEMA')
    quoted_uzp_schema = _quote_schema(demographics_schema, 'DEMOGRAPHICS_SCHEMA')
    sources = [f'{quoted_schema}.{table}' for table in SOURCES]
    sources.extend(f'{quoted_uzp_schema}.{table}' for table in (DEMOGRAPHICS_SOURCE, RED_TABLE_SOURCE))
    stage_sql = STAGE_SQL.format(schema=quoted_schema.replace('%', '%%'))
    demographics_sql = DEMOGRAPHICS_SQL.format(schema=quoted_uzp_schema)
    year_sql = YEAR_SQL.format(uzp_schema=quoted_uzp_schema.replace('%', '%%'))
    period_end = _next_month(last)
    metrics = []
    missing_tenure_months = []
    with connection:
        with connection.cursor() as cursor:
            cursor.execute('set transaction isolation level repeatable read')
            cursor.execute('set local statement_timeout = %s', (sql_timeout_min * 60_000,))
            for source in sources:
                cursor.execute('select to_regclass(%s)', (source,))
                if cursor.fetchone()[0] is None:
                    raise RuntimeError(f'В базе отсутствует {source}')
            progress(f'Загрузка во временную таблицу · {TENURE_START:%Y-%m} — {last:%Y-%m} · один запрос к ведомости')
            stage_started = perf_counter()
            cursor.execute(stage_sql, {
                'tenure_start': TENURE_START, 'report_start': REPORT_START, 'period_end': period_end,
            })
            progress(f'Временная таблица готова за {(perf_counter() - stage_started) / 60:.1f} мин · проверяю покрытие месяцев')
            cursor.execute('analyze portfolio_rows')
            cursor.execute(MONTH_STATS_SQL)
            stats = {month: (snapshots, people, fot) for month, snapshots, people, fot in cursor.fetchall()}
            month = TENURE_START
            while month <= last:
                snapshots, people, fot = stats.get(month, (0, 0, None))
                if month >= REPORT_START:
                    if snapshots != 1:
                        raise RuntimeError(f'{month:%Y-%m}. Ожидалась одна отчётная дата, найдено {snapshots}')
                    metrics.append([month.strftime('%Y-%m'), people, str(fot) if fot is not None else None])
                    progress(f'{month:%Y-%m} · {people:,} клиентов')
                elif snapshots == 1:
                    progress(f'{month:%Y-%m} · архив для стажа · {people:,} клиентов')
                elif snapshots > 1:
                    progress(f'{month:%Y-%m} · архив для стажа · {snapshots} отчётных дат')
                else:
                    missing_tenure_months.append(month.strftime('%Y-%m'))
                    progress(f'{month:%Y-%m} · в архиве для стажа нет ведомости')
                month = _next_month(month)
            progress('Загрузка гражданства и дат рождения во временную таблицу')
            demographics_started = perf_counter()
            cursor.execute(demographics_sql)
            progress(f'Витрина клиентов загружена за {(perf_counter() - demographics_started) / 60:.1f} мин')
            progress('Расчёт портфеля, переходов и детализации по временным таблицам')
            annual_started = perf_counter()
            cursor.execute(year_sql, {
                'last_year': last.year, 'last_month': last.month, 'report_start': REPORT_START, 'period_end': period_end,
            })
            data = cursor.fetchone()[0]
            progress(f'Годовой расчёт завершён за {(perf_counter() - annual_started) / 60:.1f} мин')
    data.update(through=through, monthly=metrics,
                tenure_history_from=TENURE_START.strftime('%Y-%m'), missing_tenure_months=missing_tenure_months)
    _check_balance(data, last.year)
    return data


def write_report(data, path=ROOT / 'output/portfolio.html'):
    """Подставить агрегаты в тот же отчёт, на котором согласован эскиз."""
    fragment = TEMPLATE.read_text(encoding='utf-8')
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    payload_bytes = payload.encode('utf-8')
    data_tag = '<script type="application/json" id="portfolio-year-data">'
    if len(payload_bytes) >= REPORT_COMPRESSION_THRESHOLD:
        compressed = b64encode(gzip.compress(payload_bytes, mtime=0))
        if len(compressed) < len(payload_bytes):
            payload = compressed.decode('ascii')
            data_tag = '<script type="application/octet-stream" id="portfolio-year-data" data-compression="gzip">'
    fragment = re.sub(r'<script type="application/json" id="portfolio-year-data">.*?</script>',
                      lambda match: data_tag + payload + '</script>', fragment, count=1, flags=re.S)
    document = '''<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Зарплатный портфель</title>
<style>
body { background: #f6f8fc; margin: 1.55rem auto 2.4rem; padding: 0 clamp(.8rem, 2.6vw, 2.2rem); max-width: 96rem; }
.text-small { font-size: .85em; } .tabular-nums { font-variant-numeric: tabular-nums; }
</style></head><body>''' + fragment + '</body></html>'
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding='utf-8')
    return path
