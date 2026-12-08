"""Проверить SQL на временных таблицах синтетической базы через psql."""

import argparse
from datetime import date
import json
import subprocess
import tempfile
from pathlib import Path

from portfolio import STAGE_SQL, MONTH_STATS_SQL, YEAR_SQL, SCHEMA, REPORT_START, TENURE_START, _check_balance, _next_month, write_report


SETUP = r'''
create temp table uzp_data_payroll_m (
    report_dt date, epk_id bigint, enrollment_type int, amt numeric,
    agrmnt_num text default 'Договор', enrollment_kind_descr text default 'Основные',
    market_share_flag_name text default 'Рынок', sys_tb_id int default 38,
    sys_gosb_id int default 1, segment_name text default 'Малый бизнес',
    U&"\0069nn" text default '111'
);
create temp table uzp_dim_enrollment_type (
    enrollment_type_id int, is_portfolio_enrollment boolean, is_fot_enrollment boolean
);
insert into uzp_dim_enrollment_type values
    (1, true, true), (2, true, true), (3, false, false),
    (49, true, true), (87, true, true), (88, true, true), (89, true, true);
create temp table uzp_dim_education_organization (U&"\0069nn" text);
insert into uzp_dim_education_organization values ('222');
create temp table uzp_data_epk_consolidation (U&"\0069nn" text, reference_holding_name text);
create temp table uzp_dim_type_inn_np_nfl (U&"\0069nn" text, group_id int);
insert into uzp_dim_type_inn_np_nfl values ('333', 7), ('333', 7), ('111', 8);
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select dt::date, -1, 3, 1000 from generate_series(date '2022-01-01', date '2026-11-01', interval '1 month') dt;
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select dt::date, f.id, f.code, f.amount
from (values
    (101, 1, date '2024-01-01', date '2024-08-01', 3000),
    (101, 1, date '2025-01-01', date '2025-01-01', 3000),
    (101, 1, date '2026-01-01', date '2026-08-01', 3000),
    (102, 2, date '2024-01-01', date '2024-01-01', 100),
    (102, 1, date '2026-02-01', date '2026-09-01', 3000),
    (103, 87, date '2024-01-01', date '2024-01-01', 1400),
    (103, 89, date '2024-01-01', date '2024-01-01', 1400),
    (104, 2, date '2024-02-01', date '2024-02-01', 100),
    (104, 89, date '2024-02-01', date '2024-02-01', 3000),
    (105, 2, date '2024-01-01', date '2024-01-01', 100),
    (105, 1, date '2024-01-01', date '2024-01-01', 3000),
    (106, 1, date '2025-11-01', date '2025-12-01', 3000),
    (107, 1, date '2025-12-01', date '2025-12-01', 3000),
    (108, 1, date '2025-06-01', date '2025-10-01', 3000),
    (109, 1, date '2024-01-01', date '2024-01-01', 3000),
    (109, 1, date '2024-11-01', date '2024-12-01', 3000),
    (110, 1, date '2026-01-01', date '2026-07-01', 3000)
) f(id, code, start_date, end_date, amount)
cross join lateral generate_series(f.start_date, f.end_date, interval '1 month') dt;
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt, U&"\0069nn") values
    ('2024-02-01', 111, 1, 200, '222'), ('2024-02-01', 112, 1, 2500, '111');

insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt, U&"\0069nn")
select make_date(f.year, m, 1), f.id, f.code, f.amt, f.org
from (values
    (113, 2026, 1, 3000, '333', array[1,2,3,4,5,6,7,8]),
    (114, 2026, 1, 3000, '111', array[1,2,3,4,5,6,7,8]),
    (114, 2026, 1, 3000, '333', array[9]),
    (115, 2026, 1, 3000, '111', array[1,2,3,4,5,6,7]),
    (115, 2026, 1, 3000, '333', array[8]),
    (116, 2026, 2, 200, '111', array[1,2]),
    (116, 2026, 1, 3000, '333', array[1,2]),
    (117, 2026, 2, 200, '111', array[1,2,3,4,5,6,7,8,9,11]),
    (118, 2026, 2, 200, '111', array[1,2,3,4,5,6,7,8,11]),
    (119, 2026, 2, 200, '111', array[1,2,3,4,6,7,8,10,11]),
    (120, 2022, 1, 3000, '111', array[5,6,7,8,9,10,11,12]),
    (120, 2023, 1, 3000, '111', array[5,6,7,8,9,10]),
    (120, 2024, 1, 3000, '111', array[5,6,7,8,9,10,11,12]),
    (120, 2025, 1, 3000, '111', array[1,2,3,4,5,6,7,12]),
    (120, 2026, 49, 3000, '111', array[11]),
    (121, 2026, 49, 12000, '111', array[11]),
    (121, 2026, 1, 3000, '111', array[11]),
    (122, 2026, 49, 12001, '111', array[11]),
    (122, 2026, 1, 3000, '111', array[11]),
    (123, 2026, 1, 3000, '111', array[8,9,11]),
    (124, 2026, 1, 3000, '111', array[9,10]),
    (125, 2025, 2, 200, '111', array[12]),
    (125, 2026, 2, 200, '111', array[5,6,7,8,9,10,11]),
    (126, 2025, 1, 3000, '111', array[12]),
    (126, 2026, 1, 3000, '111', array[1,2,3,4,5,6,7]),
    (127, 2023, 1, 3000, '111', array[1,2,3,4,5,6,7,8]),
    (127, 2024, 1, 3000, '111', array[12]),
    (128, 2022, 1, 3000, '111', array[1,2,3,4,5,6,7,8]),
    (128, 2024, 1, 3000, '111', array[12]),
    (129, 2023, 1, 3000, '111', array[1,2,3,4,5,6,7,8]),
    (130, 2026, 1, 3000, '111', array[1,11]),
    (131, 2026, 1, 3000, '111', array[10,11]),
    (132, 2026, 1, 3000, '111', array[8,9,11]),
    (133, 2026, 1, 3000, '111', array[6,8,10,11]),
    (134, 2024, 1, 3000, '111', array[9]),
    (134, 2025, 1, 3000, '111', array[5,11,12]),
    (135, 2024, 1, 3000, '111', array[9,10,12]),
    (136, 2025, 1, 3000, '111', array[11])
) f(id, year, code, amt, org, months)
cross join lateral unnest(f.months) m;
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt, enrollment_kind_descr, market_share_flag_name) values
    ('2023-11-01', 120, 1, 3000, null, null), ('2023-12-01', 120, 1, 3000, null, null);
'''


EDGE_AMOUNTS = r'''
insert into uzp_dim_enrollment_type values (50, false, true), (51, true, false);
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt, sys_gosb_id, U&"\0069nn", enrollment_kind_descr)
select date '2024-03-01', e.*
from (values
    (201, 1, 3000, 1, '111', 'Основные'), (201, 1, -700, 1, '111', 'Основные'),
    (202, 1, 3000, 1, '111', 'Основные'), (202, 1, -200, 1, '111', 'Основные'),
    (203, 1, 1400, 1, '111', 'Основные'), (203, 1, 1200, 2, '111', 'Основные'),
    (204, 1, 1400, 1, '111', 'Основные'), (204, 1, 1200, 1, '112', 'Основные'),
    (205, 50, 3800, 1, '111', 'Основные'), (206, 51, 3800, 1, '111', 'Основные'),
    (null, 1, 3100, 1, '111', 'Основные'), (208, 2, 120, 1, '111', 'Основные'),
    (209, 1, 1200, 1, '111', 'Основные'), (209, 1, 3000, 1, '111', 'Дополнительные')
) e(epk_id, enrollment_type, amt, gosb, org, kind);
'''


DEMO_PAYROLL = r'''
with paths(path_id, clients, year_2024, year_2025, year_2026) as (values
    (1, 2720, 'regular', 'regular', 'regular'),
    (2,  340, 'regular', 'rare', 'regular'),
    (3,  270, 'regular', 'sporadic', 'borderline'),
    (4,  660, 'regular', null, null),
    (5,  190, 'sporadic', null, 'regular'),
    (6,  510, 'student', 'student', 'student'),
    (7,  270, 'student', 'student', 'regular'),
    (8,  280, 'self_8788', 'self_8788', 'self_8788'),
    (9,  200, 'self_89', 'self_89', 'self_8788'),
    (10,  70, 'student', 'mixed', 'mixed'),
    (11, 350, 'rare', 'rare', 'rare'),
    (12, 340, 'sporadic', 'sporadic', 'sporadic'),
    (13, 420, 'year_end', 'year_end', 'borderline'),
    (14, 220, 'new_dec', 'regular', 'regular'),
    (15, 290, 'new_nov', 'regular', 'rare'),
    (16, 580, 'new_midyear', 'regular', 'regular'),
    (17, 290, null, 'regular', 'regular'),
    (18, 220, null, 'new_dec', 'regular'),
    (19, 100, null, 'new_nov', 'regular'),
    (20, 130, null, 'new_midyear', 'rare'),
    (21, 350, null, null, 'regular'),
    (22, 450, null, null, 'new_midyear'),
    (23, 300, null, null, 'new_nov'),
    (24, 230, null, null, 'student'),
    (25, 210, null, null, 'self_89'),
    (26, 800, 'regular', 'regular', null),
    (27, 250, null, 'regular', null),
    (28, 200, null, 'new_nov', null),
    (29, 500, null, 'new_midyear', null),
    (30, 190, 'tik_cik', 'tik_cik', 'gph'),
    (31, 170, null, 'student_tik_cik', 'student_tik_cik'),
    (32, 260, 'gph', 'gph', 'gph'),
    (33, 180, 'regular', 'gph', 'gph'),
    (34,  95, null, null, 'tik_cik')
), patterns(name, months, codes) as (values
    ('regular', array[1,2,3,4,5,6,7,8,9,10,11,12], array[1]),
    ('borderline', array[1,2,4,5,7,10,11], array[1]),
    ('rare', array[2,8], array[1]),
    ('sporadic', array[1,3,6,8,11], array[1]),
    ('year_end', array[2,5,11,12], array[1]),
    ('new_midyear', array[8,9,10,11,12], array[1]),
    ('new_nov', array[11,12], array[1]),
    ('new_dec', array[12], array[1]),
    ('student', array[1,2,3,4,5,9,10,11,12], array[2]),
    ('self_8788', array[2,5,8,11], array[87]),
    ('self_89', array[1,4,7,10], array[89]),
    ('mixed', array[3,6,9,11], array[2,89]),
    ('tik_cik', array[1,3,5,8,10,11], array[1]),
    ('student_tik_cik', array[3,4,6,9,10,11], array[1,2]),
    ('gph', array[1,2,3,4,5,6,7,8,9,10,11,12], array[49])
)
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt, U&"\0069nn")
select make_date(activity.year, month.number, 1), p.path_id * 100000 + client.number,
    code.number, case when code.number = 2 then 200 else 3100 end,
    case when activity.name in ('tik_cik', 'student_tik_cik') and code.number = 1 then '333' else '111' end
from paths p
cross join lateral (values
    (2022, case when p.path_id in (1, 2, 4, 6, 8, 30, 32, 33) then p.year_2024 end),
    (2023, case when p.path_id in (1, 2, 3, 4, 6, 7, 8, 30, 32, 33) then p.year_2024 end),
    (2024, p.year_2024), (2025, p.year_2025), (2026, p.year_2026)
) activity(year, name)
join patterns k on k.name = activity.name
cross join lateral generate_series(1, p.clients) client(number)
cross join lateral unnest(k.months) month(number)
cross join lateral unnest(k.codes) code(number)
where (activity.year < 2026 or month.number <= 11)
  and (activity.year >= 2024 or client.number <= p.clients * (activity.year - 2020) / 4);
'''


def run_sql(psql, extra_payroll='', verify_clients=False):
    last_month = date(2026, 11, 1)
    report_start = f"date '{REPORT_START}'"
    commands = [
        'begin;', SETUP, extra_payroll,
        STAGE_SQL.replace(f'{SCHEMA}.', 'pg_temp.')
        .replace('%(tenure_start)s', f"date '{TENURE_START}'")
        .replace('%(report_start)s', report_start)
        .replace('%(period_end)s', f"date '{_next_month(last_month)}'"),
        MONTH_STATS_SQL + ';',
        YEAR_SQL.replace('%(last_year)s', str(last_month.year)).replace('%(last_month)s', str(last_month.month))
        .replace('%(report_start)s', report_start),
    ]
    if verify_clients:
        commands.append('''
            select json_agg(json_build_array(epk_id, year, category, quality_mask))
            from portfolio_annual where epk_id = 109 or epk_id between 113 and 136
        ;''')
    commands.append('rollback;')
    result = subprocess.run([*psql, '-qXAt', '-v', 'ON_ERROR_STOP=1'], input='\n'.join(commands),
                            text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result.stdout.splitlines()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, help='Сохранить отчёт с расширенным набором синтетических данных')
    parser.add_argument('psql', nargs=argparse.REMAINDER, help='Исполняемый файл psql и параметры соединения')
    args = parser.parse_args()
    lines = run_sql(args.psql, verify_clients=True)
    archive_months = (REPORT_START.year - TENURE_START.year) * 12
    assert lines[archive_months].strip() == '2024-01-01|1|5|12000', lines[archive_months]
    assert lines[archive_months + 1].strip() == '2024-02-01|1|3|6300', lines[archive_months + 1]
    edge_lines = run_sql(args.psql, EDGE_AMOUNTS)
    assert edge_lines[archive_months + 2].strip() == '2024-03-01|1|5|15620', edge_lines[archive_months + 2]
    data = json.loads(lines[-2])
    _check_balance(data, 2026)
    expected = {
        (2024, 'self_8788', 2024, 'self_8788'),
        (2024, 'mixed_special', 2024, 'mixed_special'),
        (2024, 'new_active_long', 2024, 'new_active_long'),
        (2025, 'rare', 2024, 'stable'),
        (2025, 'new_active_short', 2025, 'new_active_short'),
        (2025, 'other', 2025, 'other'),
        (2026, 'stable', 2024, 'student'),
        (2026, 'stable', 2024, 'stable'),
        (2026, 'undetermined', 2026, 'undetermined'),
    }
    assert expected <= {tuple(row[:4]) for row in data['cells']}, data['cells']
    transitions = {tuple(row[:6]) for row in data['cells']}
    assert (2025, 'rare', 2024, 'stable', 1, 'rare') in transitions
    assert (2026, 'stable', 2024, 'stable', 1, 'rare') in transitions
    assert (2026, 'stable', 2024, 'student', 1, None) in transitions
    expectations = {
        (113, 2026, 'tik_cik', 8), (114, 2026, 'stable', 8), (115, 2026, 'tik_cik', 8),
        (116, 2026, 'student_tik_cik', 0), (117, 2026, 'student', 8),
        (118, 2026, 'student', 0), (119, 2026, 'student', 0),
        (120, 2024, 'stable', 14), (120, 2025, 'stable', 6), (120, 2026, 'rare', 7),
        (121, 2026, 'new_active_short', 0), (122, 2026, 'new_active_short', 1),
        (123, 2026, 'new_active_long', 0), (124, 2026, 'rare', 0), (125, 2026, 'student', 0),
        (126, 2026, 'undetermined', 8),
        (127, 2024, 'new_active_short', 2), (128, 2024, 'new_active_short', 0),
        (109, 2024, 'other', 0), (130, 2026, 'rare', 0), (131, 2026, 'new_active_short', 0),
        (132, 2026, 'new_active_long', 0), (133, 2026, 'other', 0), (134, 2025, 'other', 0),
        (135, 2024, 'new_active_long', 0), (136, 2025, 'rare', 0),
    }
    clients = {tuple(row) for row in json.loads(lines[-1])}
    assert expectations <= clients, expectations - clients
    assert all(year >= REPORT_START.year and client != 129 for client, year, _, _ in clients)
    assert all(year >= REPORT_START.year and first_year >= REPORT_START.year
               for year, _, first_year, *_ in data['cells'])
    with tempfile.TemporaryDirectory() as output:
        report = write_report(dict(data, through='2026-11'), Path(output) / 'portfolio.html')
        assert '"changes":' in report.read_text(encoding='utf-8')
    print('Проверены ФОТ, группы портфеля, ТИК/ЦИК, признаки качества, годовой баланс и отчёт.')
    if args.report:
        lines = run_sql(args.psql, DEMO_PAYROLL)
        demo = json.loads(lines[-1])
        _check_balance(demo, 2026)
        print(write_report(dict(demo, through='2026-11', synthetic=True,
                                tenure_history_from=TENURE_START.strftime('%Y-%m'), missing_tenure_months=[]), args.report))


if __name__ == '__main__':
    main()
