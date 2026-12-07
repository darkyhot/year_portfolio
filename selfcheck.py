"""Проверить SQL на временных таблицах синтетической базы через psql."""

import argparse
from datetime import date
import json
import subprocess
import tempfile
from pathlib import Path

from portfolio import MONTH_SQL, YEAR_SQL, SCHEMA, _check_balance, _next_month, write_report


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
    (87, true, true), (88, true, true), (89, true, true);
create temp table uzp_dim_education_organization (U&"\0069nn" text);
insert into uzp_dim_education_organization values ('222');
create temp table uzp_data_epk_consolidation (U&"\0069nn" text, reference_holding_name text);
create temp table portfolio_monthly (
    epk_id bigint, month_start date, student boolean, self_8788 boolean, self_89 boolean, other_code boolean
);
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select dt::date, -1, 3, 1000 from generate_series(date '2024-01-01', date '2026-11-01', interval '1 month') dt;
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
'''


DEMO_PAYROLL = '''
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
    (29, 500, null, 'new_midyear', null)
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
    ('mixed', array[3,6,9,11], array[2,89])
)
insert into uzp_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select make_date(activity.year, month.number, 1), p.path_id * 100000 + client.number,
    code.number, case when code.number = 2 then 200 else 3100 end
from paths p
cross join lateral (values (2024, p.year_2024), (2025, p.year_2025), (2026, p.year_2026)) activity(year, name)
join patterns k on k.name = activity.name
cross join lateral generate_series(1, p.clients) client(number)
cross join lateral unnest(k.months) month(number)
cross join lateral unnest(k.codes) code(number)
where activity.year < 2026 or month.number <= 11;
'''


def run_sql(psql, extra_payroll=''):
    commands = ['begin;', SETUP, extra_payroll]
    month = date(2024, 1, 1)
    while month <= date(2026, 11, 1):
        next_month = _next_month(month)
        commands.append(MONTH_SQL.replace(f'{SCHEMA}.', 'pg_temp.')
                        .replace('%(month_start)s', f"date '{month}'")
                        .replace('%(month_end)s', f"date '{next_month}'"))
        commands.append('drop table portfolio_rows;')
        month = next_month
    commands.append(YEAR_SQL.replace('%(last_year)s', '2026').replace('%(last_month)s', '11'))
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
    lines = run_sql(args.psql)
    assert lines[0].strip() == '1|5|12000', lines[0]
    assert lines[1].strip() == '1|3|6300', lines[1]
    data = json.loads(lines[-1])
    _check_balance(data, 2026)
    expected = {
        (2024, 'self_8788', 2024, 'self_8788'),
        (2024, 'mixed_special', 2024, 'mixed_special'),
        (2024, 'active_year_end', 2024, 'active_year_end'),
        (2025, 'rare', 2024, 'stable'),
        (2025, 'new_nov', 2025, 'new_nov'),
        (2025, 'new_dec', 2025, 'new_dec'),
        (2025, 'new_summer_autumn', 2025, 'new_summer_autumn'),
        (2026, 'stable', 2024, 'student'),
        (2026, 'stable', 2024, 'stable'),
        (2026, 'undetermined', 2026, 'undetermined'),
    }
    assert expected <= {tuple(row[:4]) for row in data['cells']}, data['cells']
    transitions = {tuple(row) for row in data['cells']}
    assert (2025, 'rare', 2024, 'stable', 1, 'rare') in transitions
    assert (2026, 'stable', 2024, 'stable', 1, 'rare') in transitions
    assert (2026, 'stable', 2024, 'student', 1, None) in transitions
    with tempfile.TemporaryDirectory() as output:
        report = write_report(dict(data, through='2026-11'), Path(output) / 'portfolio.html')
        assert '"changes":' in report.read_text(encoding='utf-8')
    print('Проверены отбор ФОТ и портфеля, группы первого года, пересечения кодов, годовой баланс и отчёт.')
    if args.report:
        lines = run_sql(args.psql, DEMO_PAYROLL)
        demo = json.loads(lines[-1])
        _check_balance(demo, 2026)
        print(write_report(dict(demo, through='2026-11', synthetic=True), args.report))


if __name__ == '__main__':
    main()
