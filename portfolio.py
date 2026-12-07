"""Рассчитать портфель в базе и сохранить отчёт с агрегированными числами."""

import json
from datetime import date
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent
REPORT_START = date(2024, 1, 1)
TENURE_START = REPORT_START.replace(year=REPORT_START.year - 2)
SCHEMA = 's_grnplm_ld_salesntwrk_data_r1'
SOURCES = (
    'uzp_data_payroll_m', 'uzp_dim_education_organization',
    'uzp_dim_enrollment_type', 'uzp_data_epk_consolidation', 'uzp_dim_type_inn_np_nfl',
)
MONTH_SQL = (ROOT / 'portfolio_month.sql').read_text(encoding='utf-8')
YEAR_SQL = (ROOT / 'portfolio_year.sql').read_text(encoding='utf-8')
TEMPLATE = ROOT / 'output/portfolio-return-preview.html'


def _next_month(month):
    return date(month.year + (month.month == 12), month.month % 12 + 1, 1)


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


def calculate(connection, through, progress=print):
    """Выполнить помесячный отбор в одной транзакции и вернуть агрегаты."""
    last = date.fromisoformat(f'{through}-01')
    if last < REPORT_START:
        raise ValueError('Укажите последний закрытый месяц в формате ГГГГ-ММ начиная с 2024-01')
    month = TENURE_START
    metrics = []
    missing_tenure_months = []
    with connection:
        with connection.cursor() as cursor:
            cursor.execute('set transaction isolation level repeatable read')
            cursor.execute('set local statement_timeout = 600000')
            for table in SOURCES:
                cursor.execute('select to_regclass(%s)', (f'{SCHEMA}.{table}',))
                if cursor.fetchone()[0] is None:
                    raise RuntimeError(f'В базе отсутствует {SCHEMA}.{table}')
            cursor.execute('''
                create temp table portfolio_monthly (
                    epk_id bigint, month_start date, student boolean,
                    self_8788 boolean, self_89 boolean, other_code boolean,
                    tik_cik boolean, non_tik_cik boolean, portfolio_amt numeric, gph_amt numeric
                ) on commit drop
            ''')
            cursor.execute('''
                create temp table portfolio_tenure_monthly (
                    epk_id bigint, month_start date
                ) on commit drop
            ''')
            while month <= last:
                next_month = _next_month(month)
                report_month = month >= REPORT_START
                cursor.execute(MONTH_SQL, {
                    'month_start': month, 'month_end': next_month, 'report_month': report_month,
                })
                snapshots, people, fot = cursor.fetchone()
                if report_month:
                    if snapshots != 1:
                        raise RuntimeError(f'{month:%Y-%m}. Ожидалась одна отчётная дата, найдено {snapshots}')
                    metrics.append([month.strftime('%Y-%m'), people, str(fot) if fot is not None else None])
                    progress(f'{month:%Y-%m} · {people:,} клиентов')
                elif snapshots:
                    progress(f'{month:%Y-%m} · архив для стажа · {people:,} клиентов')
                else:
                    missing_tenure_months.append(month.strftime('%Y-%m'))
                    progress(f'{month:%Y-%m} · в архиве для стажа нет ведомости')
                cursor.execute('drop table portfolio_rows')
                month = next_month
            cursor.execute('analyze portfolio_monthly')
            cursor.execute('analyze portfolio_tenure_monthly')
            cursor.execute(YEAR_SQL, {'last_year': last.year, 'last_month': last.month})
            data = cursor.fetchone()[0]
    data.update(through=through, monthly=metrics,
                tenure_history_from=TENURE_START.strftime('%Y-%m'), missing_tenure_months=missing_tenure_months)
    _check_balance(data, last.year)
    return data


def write_report(data, path=ROOT / 'output/portfolio.html'):
    """Подставить агрегаты в тот же отчёт, на котором согласован эскиз."""
    fragment = TEMPLATE.read_text(encoding='utf-8')
    payload = json.dumps(data, ensure_ascii=False).replace('<', '\\u003c')
    fragment = re.sub(r'(<script type="application/json" id="portfolio-year-data">).*?(</script>)',
                      lambda match: match[1] + payload + match[2], fragment, count=1, flags=re.S)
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
