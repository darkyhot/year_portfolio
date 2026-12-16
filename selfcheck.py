"""Проверить SQL на временных таблицах синтетической базы через psql."""

import argparse
import gzip
from base64 import b64decode
from collections import Counter
from datetime import date
from fractions import Fraction
import json
import re
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from portfolio import (
    STAGE_SQL, DEMOGRAPHICS_SQL, DETAIL_SECTIONS, EXPORT_SQL, MONTH_STATS_SQL, YEAR_SQL, REPORT_START, TENURE_START,
    _DetailBlocks, _check_balance, _next_month, _read_report_rows, write_report,
)


SETUP = r'''
create temp table yva_etl_epk_campaign_daily_r_materialized (
    epk_id bigint, cmpn_ctzshp_cntry_name text, birth_dt timestamp,
    row_actual_from timestamp
);
create temp table fl_prom_v2_ssa (
    report_dt date, epk_id bigint, amt_fot_tm numeric, amt_fot_prm numeric
);
create temp table mis_data_payroll_m (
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
insert into uzp_dim_education_organization values ('222'), ('222');
create temp table uzp_data_epk_consolidation (
    U&"\0069nn" text, reference_holding_name text, segment_name text, industry_name text, company_name text,
    status_id int default 1, is_parent boolean default true,
    epk_create_dttm timestamp default timestamp '2025-01-01', epk_id bigint default 1,
    report_id bigint default 1
);
insert into uzp_data_epk_consolidation values
    ('111', null, 'Малый бизнес', 'Торговля', 'Торговая компания', 1, true),
    ('111', null, ' ', 'Торговля', ' ', 1, false),
    ('222', null, 'Государственный сектор', 'Образование', 'Учебный центр', 1, true),
    ('333', null, 'Государственный сектор', 'Государственное управление', 'Избирательная комиссия', 1, true);
create temp table uzp_dim_type_inn_np_nfl (U&"\0069nn" text, group_id int);
insert into uzp_dim_type_inn_np_nfl values ('333', 7), ('333', 7), ('222', 4), ('222', 5), ('111', 8);
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select dt::date, -1, 3, 1000 from generate_series(date '2022-01-01', date '2026-11-01', interval '1 month') dt;
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select dt::date, f.id, f.code, f.amount, case when f.id in (102, 104) and f.code = 2 then '222' else '111' end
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
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, U&"\0069nn") values
    ('2024-02-01', 111, 1, 200, '222'), ('2024-02-01', 112, 1, 2500, '111');

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, U&"\0069nn")
select make_date(f.year, m, 1), f.id, f.code, f.amt, f.org
from (values
    (113, 2026, 1, 3000, '333', array[1,2,3,4,5,6,7,8]),
    (114, 2026, 1, 3000, '111', array[1,2,3,4,5,6,7,8]),
    (114, 2026, 1, 3000, '333', array[9]),
    (115, 2026, 1, 3000, '111', array[1,2,3,4,5,6,7]),
    (115, 2026, 1, 3000, '333', array[8]),
    (116, 2026, 2, 200, '222', array[1,2]),
    (116, 2026, 1, 3000, '333', array[1,2]),
    (117, 2026, 2, 200, '111', array[1,2,3,4,5,6,7,8,9,11]),
    (118, 2026, 2, 200, '222', array[1,2,3,4,5,6,7,8,11]),
    (119, 2026, 2, 200, '222', array[1,2,3,4,6,7,8,10,11]),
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
    (125, 2025, 2, 200, '222', array[12]),
    (125, 2026, 2, 200, '222', array[5,6,7,8,9,10,11]),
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
    (136, 2025, 1, 3000, '111', array[11]),
    (137, 2026, 1, 200, '222', array[7,8]),
    (137, 2026, 1, 3000, '111', array[1,2,3,4,5,6,7]),
    (138, 2026, 1, 3000, '222', array[7,8]),
    (138, 2026, 1, 3000, '111', array[1,2,3,4,5,6,7,8]),
    (139, 2026, 1, 3000, '222', array[2,3]),
    (139, 2026, 49, 3000, '111', array[2,3]),
    (139, 2026, 87, 3000, '111', array[2,3]),
    (140, 2026, 2, 200, '111', array[3,4])
) f(id, year, code, amt, org, months)
cross join lateral unnest(f.months) m;
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, enrollment_kind_descr, market_share_flag_name) values
    ('2023-11-01', 120, 1, 3000, null, null), ('2023-12-01', 120, 1, 3000, null, null);
'''


EDGE_AMOUNTS = r'''
insert into uzp_dim_enrollment_type values (50, false, true), (51, true, false);
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, sys_gosb_id, U&"\0069nn", enrollment_kind_descr)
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


EDGE_COMPANIES = r'''
insert into uzp_data_epk_consolidation values
    ('444', null, 'Микробизнес', 'Торговля', 'Магазин'),
    ('555', null, 'Средний бизнес', 'Производство', ' Завод '),
    ('555', null, '', 'Производство', ' '),
    ('666', null, 'Крупный бизнес', 'Услуги', 'Сервисная компания');
insert into mis_data_payroll_m
    (report_dt, epk_id, enrollment_type, amt, inn, sys_tb_id, sys_gosb_id, agrmnt_num)
values
    ('2026-03-01', 301, 1, 30000, '444', 41, 10, 'Договор'),
    ('2026-10-01', 301, 1, 3300, '555', 41, 10, 'Договор'),
    ('2026-10-01', 301, 1, 3200, '555', 41, 11, 'Договор'),
    ('2026-10-01', 301, 1, 6200, '666', 41, 10, 'Договор'),
    ('2026-09-01', 302, 49, 3100, '555', 41, 10, 'Договор'),
    ('2026-02-01', 303, 1, 4500, '444', 41, 10, 'Договор'),
    ('2026-10-01', 303, 1, 4500, '0', 41, 10, 'Единичное платежное поручение'),
    ('2026-08-01', 304, 1, 4500, '777', 41, 10, 'Договор'),
    ('2026-09-01', 305, 1, 4500, '555', 41, 10, 'Договор'),
    ('2026-09-01', 305, 1, 4500, '666', 41, 10, 'Договор');
'''


EDGE_EDUCATION = r'''
insert into uzp_dim_type_inn_np_nfl values
    ('9103', 3), ('9104', 4), ('9105', 5), ('9107', 4), ('9107', 5), ('9107', 5), ('9108', 8), ('9109', 6);
insert into uzp_dim_education_organization values ('9106');
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
values ('2024-04-01', 901, 1, 4000, '9104'), ('2024-04-01', 902, 1, 4000, '9105'),
       ('2024-04-01', 903, 1, 200, '9106'), ('2024-04-01', 904, 1, 4000, '9107'),
       ('2024-04-01', 905, 1, 200, '9104'), ('2024-04-01', 906, 1, 4000, '9108'),
       ('2024-04-01', 907, 1, 4000, '9103'), ('2024-04-01', 908, 1, 4000, '9109');
'''


EDGE_PAYER_COUNTS = r'''
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select make_date(2025, month, 1), epk, 1, 4500, org
from (values
    (921, '555', array[1,2,3,4,5,6,7,8]),
    (922, '555', array[1,2,3,4,5]),
    (922, '666', array[6,7,8,9,10]),
    (923, '555', array[4]),
    (923, '666', array[4]),
    (923, '777', array[4]),
    (924, '555', array[1]),
    (924, '666', array[4]),
    (924, '777', array[7]),
    (926, '555', array[4]),
    (927, '555', array[1,2,3,4,5,6,7,8,9])
) schedules(epk, org, months)
cross join lateral unnest(months) as active(month);

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn, sys_gosb_id, agrmnt_num)
values ('2025-01-01', 921, 1, 4500, '0555', 42, 'Договор'),
       ('2025-01-01', 921, 1, 1000, '777', 42, 'Договор'),
       ('2025-01-01', 925, 1, 4500, '0', 42, 'Единичное платежное поручение'),
       ('2025-04-01', 926, 1, 4500, '0', 42, 'Единичное платежное поручение'),
       ('2026-04-01', 921, 1, 4500, '666', 42, 'Договор');
'''


EDGE_COMPANY_RANKING = r'''
insert into uzp_data_epk_consolidation
select case when company = 1 then '08201' else (8200 + company)::text end,
    null, 'Малый бизнес', 'Услуги', 'Компания ' || company
from generate_series(1, 12) company;
insert into uzp_data_epk_consolidation values
    ('8201', null, 'Микробизнес', 'Торговля', 'А — региональный филиал', 1, false, '2026-01-01', 9999);
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select date '2024-06-01', 10000 + company * 100 + person,
    case when person <= company then 49 else 1 end, 4500, (8200 + company)::text
from generate_series(1, 12) company
cross join lateral generate_series(1, 30 - (company + 1) / 2) person;
insert into fl_prom_v2_ssa
select date '2024-06-30', epk_id, amt, 0
from mis_data_payroll_m
where epk_id between 10101 and 11229 and enrollment_type = 49;
'''


EDGE_COMPANY_PROFILES = r'''
insert into uzp_data_epk_consolidation values
    ('09701', null, 'Малый бизнес', 'Торговля', 'Компания А'),
    ('9702', null, 'Крупный бизнес', 'Услуги', 'Компания Б'),
    ('9703', null, 'Крупный бизнес', 'Производство', 'Компания В');
insert into uzp_dim_type_inn_np_nfl values ('9705', 6), ('9705', 7), ('9706', 7);

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select make_date(2026, month, 1), epk, code, 4500, org
from (values
    (97101, '9701', 1, array[1,2]),
    (97101, '9702', 1, array[1,2,3,4,5,6,7,8,9,10]),
    (97102, '9701', 1, array[1,2]),
    (97102, '9702', 1, array[3,4,5,6,7,8,9,10,11,12]),
    (97103, '9701', 1, array[3]),
    (97103, '9702', 3, array[3]),
    (97104, '9701', 1, array[1,2,3]),
    (97105, '9701', 1, array[1,2,3,4,5,6,7,8]),
    (97301, '9703', 1, array[1,2,3,7,8,9]),
    (97301, '9702', 1, array[1,2,3,4,5,6,7,8,9,10,11,12]),
    (97302, '9703', 1, array[1,2,4,5,7,8,10,11]),
    (97303, '9703', 1, array[1,2,3,4,5,8,9,10,11,12]),
    (97401, '9704', 1, array[5,6]),
    (97402, '9704', 1, array[5,6,7]),
    (97501, '9705', 1, array[5,6]),
    (97601, '9706', 1, array[5]),
    (97701, '9707', 1, array[5]),
    (97702, '9707', 1, array[5,6,7]),
    (97703, '9707', 1, array[5,6,12])
) schedules(epk, org, code, months)
cross join lateral unnest(months) as active(month);

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn, sys_tb_id, sys_gosb_id)
values ('2026-03-01', 97103, 1, 4500, '09701', 41, 12);
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn, agrmnt_num)
values ('2026-03-01', 97103, 1, 4500, '0', 'Единичное платежное поручение');
'''


EDGE_RECIPIENT_TIMING = r'''
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select make_date(year, month, 1), epk, code, 4500, org
from (values
    (911, 2025, 87, '111', array[1,2,3,4,5,6,7,8]),
    (912, 2025, 89, '111', array[11,12]),
    (913, 2025, 89, '111', array[8,9,10,11,12]),
    (914, 2025, 1, '222', array[4]),
    (915, 2025, 1, '222', array[3,5,7]),
    (916, 2024, 89, '111', array[1,2,3,4,5,6,7,8]),
    (916, 2025, 1, '111', array[2]),
    (917, 2026, 1, '222', array[1,2,3,4,5,6,7])
) schedules(epk, year, code, org, months)
cross join lateral unnest(months) as active(month);
'''


EDGE_DEMOGRAPHICS = r'''
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select date '2026-03-01', epk_id, case when epk_id = 402 then 49 else 1 end, 4500
from generate_series(401, 409) epk_id;
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
values ('2024-03-01', 420, 1, 4500), ('2026-03-01', 420, 1, 4500);

insert into yva_etl_epk_campaign_daily_r_materialized values
    (401, 'Старая запись', '1970-01-01', '2022-01-01'),
    (401, ' Россия ', '2011-11-30', '2023-01-01'),
    (401, ' Россия ', '2011-11-30', '2023-01-01'),
    (401, 'Будущая запись', '1970-01-01', current_date + 1),
    (402, 'Казахстан', '2006-11-30', '2023-01-01'),
    (403, 'Россия', '2006-12-01', '2023-01-01'),
    (404, ' ', '1936-11-30', '2023-01-01'),
    (405, 'Россия', '2011-12-01', '2023-01-01'),
    (406, 'Россия', '1935-11-30', '2023-01-01'),
    (407, 'Россия', null, '2023-01-01'),
    (409, 'Россия', '1996-11-30', '2023-01-01'),
    (420, 'Беларусь', '2004-12-31', '2023-01-01');
'''


EDGE_PAYMENT_BANDS = r'''
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select date '2026-03-01', 600 + step * 2 + side,
    case when step = 0 then 2 else 1 end,
    threshold - case when side = 0 then 0.01 else 0 end
from (values (0, 2500), (1, 10000), (2, 50000), (3, 75000),
             (4, 150000), (5, 500000), (6, 1000000)) bands(step, threshold)
cross join (values (0), (1)) edges(side);
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
values ('2026-03-01', 630, 1, 6500, '111'), ('2026-03-01', 630, 1, 3500, '222'),
       ('2026-08-01', 630, 1, 10000, '111'), ('2026-08-01', 630, 3, 1000000, '111');
'''


EDGE_RED_TABLE = r'''
insert into fl_prom_v2_ssa values
    ('2024-01-31', 101, 100, 50),
    ('2024-01-31', 101, -100, -20),
    ('2024-02-29', 101, 0, 100),
    ('2024-03-31', 101, 150, null),
    ('2024-04-30', 101, 10, 0),
    ('2025-01-31', 101, 200, 100),
    ('2025-02-28', 101, -200, 100),
    ('2026-11-30', 101, null, 100),
    ('2026-11-29', 101, 100, 0),
    ('2026-08-31', 102, 0, 100),
    ('2026-08-31', 102, 0, -100),
    ('2026-09-30', 102, 80, 40),
    ('2026-09-30', 102, 20, -40),
    ('2026-09-30', 113, -10, 0),
    ('2026-10-31', 113, 100, 100),
    ('2026-10-31', 113, -100, -50),
    ('2026-08-31', 700, 0, 100),
    ('2026-09-30', 700, 100, 0);
'''


EDGE_SHIFT_PATTERNS = r'''
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
select make_date(year, month, 1), epk, 1, 4500
from (values
    (801, 2025, array[1,2,3,7,8,9]),
    (802, 2026, array[1,2,4,5,7,8,10,11]),
    (803, 2026, array[1,5,9]),
    (804, 2026, array[1,2,3,7,8,9]),
    (805, 2025, array[12]),
    (805, 2026, array[2]),
    (806, 2025, array[1,2,3,7,8,9,10,11,12]),
    (807, 2025, array[3,7,11]),
    (808, 2025, array[3,7,12]),
    (809, 2025, array[1,2,3,4,5,6,7,8,9,10,11,12]),
    (810, 2025, array[1,8]),
    (811, 2025, array[5,6,8,9])
) schedules(epk, year, months)
cross join lateral unnest(months) as active(month);

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt)
values ('2026-12-01', -1, 3, 1000);
'''


EDGE_STABLE_BASE = r'''
insert into uzp_data_epk_consolidation values
    ('09911', 'Тестовый холдинг', 'Тестовый сегмент', 'Тестовый транспорт', 'Тест А'),
    ('9912', 'Тестовый холдинг', 'Тестовый сегмент', 'Тестовый транспорт', 'Тест Б'),
    ('9913', null, null, null, 'Тест В'),
    ('9914', null, null, 'Тестовые услуги', 'Тест Г'),
    ('9915', null, null, 'Тестовые услуги', 'Тест Д');

update uzp_data_epk_consolidation
set epk_create_dttm = timestamp '2025-02-01', epk_id = 20, status_id = 2
where inn = '09911';
insert into uzp_data_epk_consolidation values
    ('9911', 'А — региональный холдинг', 'Микро', 'А — региональная отрасль', 'А — филиал', 1, false, '2024-01-01', 90, 1),
    ('9911', 'А — будущий холдинг', 'Микро', 'А — будущая отрасль', 'А — новая головная', 1, true, '2026-02-01', 80, 1),
    ('9911', 'А — прежний холдинг', 'Микро', 'А — прежняя отрасль', 'А — головная без отчёта', 1, true, '2025-01-01', 60, null),
    ('9911', 'А — дубль холдинга', 'Микро', 'А — дубль отрасли', 'А — дубль головной', 1, true, '2025-02-01', 10, 1);

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select make_date(year, month, 1), epk, 1, 4500, org
from (values
    (991101, '9911', 2025, 10), (991101, '9911', 2026, 10),
    (991102, '9911', 2025, 10), (991102, '9911', 2026, 1),
    (991103, '9911', 2026, 10),
    (991104, '9911', 2025, 9), (991104, '9911', 2026, 9),
    (991105, '9911', 2025, 1),
    (991101, '9912', 2026, 10), (991106, '9912', 2025, 10), (991107, '9912', 2026, 1)
) schedules(epk, org, year, months)
cross join lateral generate_series(1, months) month;

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select make_date(2026, month, 1), org * 100 + person, 1, 4500, org::text
from (values (9913, 5, 4), (9914, 11, 9), (9915, 10, 10)) cases(org, people, stable)
cross join lateral generate_series(1, people) person
cross join lateral generate_series(1, case when person <= stable then 10 else 1 end) month;

insert into uzp_data_epk_consolidation
select org::text, 'Холдинг ' || org, null, 'Тестовые рейтинги', 'Компания ' || org
from generate_series(99500, 99604) org;

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select make_date(2026, month, 1), org * 100, 1, 4500, org::text
from generate_series(99500, 99604) org
cross join generate_series(1, 10) month;
'''


EDGE_RZD = r'''
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn, sys_tb_id, sys_gosb_id)
select make_date(year, month, 1), epk, 1, amount, payer, 41, gosb
from (values
    (95501, 2025, 1, 2, 40000, '7708503727', 1009),
    (95501, 2026, 1, 1, 91000, '111', 9201),
    (95502, 2025, 1, 10, 100000, '7708503727', 9202),
    (95502, 2025, 10, 10, 40000, '7708503727', 9203),
    (95502, 2025, 10, 10, 60000, '111', 9203),
    (95502, 2026, 1, 10, 95000, '7708503727', 9204),
    (95503, 2025, 1, 1, 90000, '7708503727', 9203),
    (95503, 2026, 1, 9, 90000, '7708503727', 9203),
    (95504, 2026, 2, 2, 50000, '7708503727', 9204),
    (95505, 2026, 9, 10, 70000, '7708503727', 9205),
    (95505, 2026, 10, 10, 50000, '7708503727', 9206),
    (95506, 2024, 3, 3, 50000, '7708503727', 9204),
    (95506, 2026, 10, 10, 50000, '7708503727', 9204),
    (95507, 2026, 6, 6, 70000, '7708503727', 9205),
    (95507, 2026, 10, 10, 50000, '7708503727', 9206),
    (95508, 2025, 9, 12, 75000, '7708503727', 9205),
    (95508, 2026, 1, 6, 75000, '7708503727', 9205),
    (95509, 2025, 1, 12, 65000, '7708503727', 9206),
    (95509, 2026, 1, 1, 65000, '7708503727', 9206),
    (95510, 2025, 7, 12, 85000, '7708503727', 9205),
    (95510, 2026, 1, 6, 85000, '7708503727', 9205),
    (95511, 2025, 6, 12, 100000, '7708503727', 9204),
    (95511, 2026, 1, 6, 100000, '7708503727', 9204),
    (95512, 2025, 10, 12, 90000, '7708503727', 9205),
    (95512, 2026, 1, 6, 90000, '7708503727', 9205),
    (95513, 2025, 1, 10, 80000, '7708503727', 9205),
    (95514, 2025, 1, 6, 65000, '7708503727', 9207),
    (95515, 2026, 1, 5, 60000, '7708503727', 9208),
    (95516, 2026, 2, 6, 82000, '7708503727', 9208)
) schedule(epk, year, starts, ends, amount, payer, gosb)
cross join lateral generate_series(starts, ends) month;

insert into yva_etl_epk_campaign_daily_r_materialized values
    (95501, null, date '1970-01-01', now() - interval '1 day'),
    (95502, null, date '1985-01-01', now() - interval '1 day'),
    (95504, null, date '1940-01-01', now() - interval '1 day'),
    (95507, null, date '1990-01-01', now() - interval '1 day');
'''


DEMO_PAYROLL = r'''
insert into uzp_data_epk_consolidation
select (1000 + n)::text, case when n > 40 and n % 7 <> 0 then 'Холдинг № ' || (1 + n / 7) end,
    (array['Микробизнес','Малый бизнес','Средний бизнес','Крупный бизнес','Государственный сектор'])[1 + n % 5],
    (array['Торговля','Образование','IT и телеком','Производство','Транспорт','Строительство','Услуги',null])[1 + (n / 3) % 8],
    case when n <= 40 then 'Образовательный центр № ' || n else 'Компания № ' || n end
from generate_series(1, 320) n;
insert into uzp_dim_education_organization
select (1000 + n)::text from generate_series(1, 40) n;
insert into uzp_dim_type_inn_np_nfl
select (1000 + n)::text, 4 + n % 2 from generate_series(1, 40) n;
update uzp_data_epk_consolidation
set segment_name = 'Государственный сектор', industry_name = 'Образование'
where inn::bigint between 1001 and 1040;

with paths(path_id, clients, year_2024, year_2025, year_2026) as (values
    (1, 2720, 'regular', 'regular', 'regular'),
    (2,  340, 'regular', 'rare', 'regular'),
    (3,  270, 'regular', 'sporadic', 'borderline'),
    (4,  660, 'regular', null, null),
    (5,  190, 'sporadic', null, 'regular'),
    (6,  510, 'university', 'university', 'university'),
    (7,  270, 'university', 'university', 'regular'),
    (8,  280, 'self_8788', 'self_8788', 'self_8788'),
    (9,  200, 'self_89', 'self_89', 'self_8788'),
    (10,  70, 'university', 'university_self_employed', 'university_self_employed'),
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
    (24, 230, null, null, 'university'),
    (25, 210, null, null, 'self_89'),
    (26, 800, 'regular', 'regular', null),
    (27, 250, null, 'regular', null),
    (28, 200, null, 'new_nov', null),
    (29, 500, null, 'new_midyear', null),
    (30, 190, 'tik_cik', 'tik_cik', 'gph'),
    (31, 170, null, 'university_tik_cik', 'university_tik_cik'),
    (32, 260, 'gph', 'gph', 'gph'),
    (33, 180, 'regular', 'gph', 'gph'),
    (34,  95, null, null, 'tik_cik'),
    (35,  40, 'shift_3_3', 'shift_3_3', 'shift_3_3'),
    (36,  60, 'shift_2_1', 'shift_2_1', 'shift_2_1'),
    (37,  30, null, 'shift_1_3', 'shift_1_3'),
    (38,  80, 'self_8788_stable', 'self_8788_stable', 'self_8788_stable'),
    (39,  65, 'university_one_month', 'university_one_month', 'university_one_month'),
    (40,  75, null, null, 'university_year_end')
), patterns(name, months, codes) as (values
    ('regular', array[1,2,3,4,5,6,7,8,9,10,11,12], array[1]),
    ('borderline', array[1,2,4,5,7,10,11], array[1]),
    ('rare', array[2,8], array[1]),
    ('sporadic', array[1,3,6,8,11], array[1]),
    ('year_end', array[2,5,11,12], array[1]),
    ('new_midyear', array[8,9,10,11,12], array[1]),
    ('new_nov', array[11,12], array[1]),
    ('new_dec', array[12], array[1]),
    ('university', array[1,2,3,4,5,9,10,11,12], array[2]),
    ('self_8788', array[2,5,8,11], array[87]),
    ('self_89', array[1,4,7,10], array[89]),
    ('university_self_employed', array[3,6,9,11], array[2,89]),
    ('tik_cik', array[1,3,5,8,10,11], array[1]),
    ('university_tik_cik', array[3,4,6,9,10,11], array[1,2]),
    ('gph', array[1,2,3,4,5,6,7,8,9,10,11,12], array[49]),
    ('shift_3_3', array[1,2,3,7,8,9], array[1]),
    ('shift_2_1', array[1,2,4,5,7,8,10,11], array[1]),
    ('shift_1_3', array[1,5,9], array[49]),
    ('self_8788_stable', array[1,2,3,4,5,6,7,8,9], array[87]),
    ('university_one_month', array[4], array[2]),
    ('university_year_end', array[10,11], array[2])
)
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, U&"\0069nn")
select make_date(activity.year, month.number, 1), p.path_id * 100000 + client.number,
    case when code.number = 2 and client.number % 4 = 0 then 1 else code.number end,
    case when code.number = 2 and client.number % 4 <> 0 then 1000 + (client.number * 73) % 1499
         when client.number % 100 < 8 then 8200
         when client.number % 100 < 39 then 38000
         when client.number % 100 < 62 then 63000
         when client.number % 100 < 88 then 102000
         when client.number % 100 < 96 then 253000
         when client.number % 100 < 99 then 560000
         else 1200000 end,
    case when activity.name in ('tik_cik', 'university_tik_cik') and code.number = 1 then '333'
        when code.number = 2 then (1001 + ((p.path_id * 37 + client.number / 12) % 40))::text
        else (1041 + ((p.path_id * 37 + client.number / 12 + activity.year * 53
            + case when client.number % 10 = 0 then month.number % 3
                   when client.number % 5 = 0 then month.number % 2 else 0 end) % 280))::text end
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

insert into uzp_data_epk_consolidation
select (1900 + n)::text, 'Группа логистики № ' || (1 + n / 4), 'Средний бизнес',
    'Транспорт', 'Логистический центр № ' || n
from generate_series(1, 16) n;

insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn)
select make_date(period.year, month, 1), 5000000 + n * 100 + person,
    1, 68000, (1900 + n)::text
from generate_series(1, 16) n
cross join (values (2025), (2026)) period(year)
cross join lateral generate_series(1, 24 + n + period.year - 2025) person
cross join lateral generate_series(1, case when person <= 22 + n then 10 else 1 end) month;

insert into uzp_data_epk_consolidation values
    ('7708503727', 'Холдинг РЖД', 'Крупный бизнес', 'Транспорт', 'Российские железные дороги');
insert into mis_data_payroll_m (report_dt, epk_id, enrollment_type, amt, inn, sys_tb_id, sys_gosb_id)
select make_date(schedule.year, month, 1), schedule.epk, 1, schedule.amount, '7708503727', 41, schedule.gosb
from (
    select 8000000 + client as epk, 2025 as year, 1 as starts,
        case when client <= 70 then 12 when client <= 110 then 5 else 4 + client % 9 end as ends,
        case when client <= 70 then 95000 else 49000 end + client % 19 * 2500 as amount,
        case when client <= 70 then 9038 + client % 3 else 9041 + client % 3 end as gosb
    from generate_series(1, 150) client
    union all
    select 8000000 + client, 2026, 1, case when client <= 70 then 11 else 7 end,
        102000 + client % 19 * 2300, 9038 + client % 3
    from generate_series(1, 110) client
    union all
    select 8100000 + client, 2026, 1 + client % 6,
        case when client <= 65 then 11 else 2 + client % 6 end,
        case when client <= 65 then 89000 else 56000 end + client % 20 * 2000, 9038 + client % 5
    from generate_series(1, 125) client
) schedule
cross join lateral generate_series(schedule.starts, schedule.ends) month;

insert into yva_etl_epk_campaign_daily_r_materialized
select epk_id,
    case when epk_id % 100 < 78 then 'Россия'
         when epk_id % 100 > 94 then null
         else (array['Узбекистан','Таджикистан','Казахстан','Кыргызстан','Беларусь','Армения',
                     'Азербайджан','Китай','Индия','Сербия','Вьетнам'])[1 + (epk_id / 10) % 11] end,
    case when epk_id % 22 <> 0 then
        make_date((1950 + ((epk_id * 37) % 59 + (epk_id * 13) % 51) / 2)::int,
            (1 + epk_id % 12)::int, (1 + epk_id % 28)::int)
    end,
    date '2023-01-01'
from (select epk_id from mis_data_payroll_m where epk_id > 0 group by epk_id) clients
where epk_id % 37 <> 0;

update yva_etl_epk_campaign_daily_r_materialized
set birth_dt = make_date(
    case when epk_id between 8000001 and 8000070 or epk_id between 8100001 and 8100065
         then 1982 + epk_id % 15 else 1968 + epk_id % 17 end::int, 1, 1)
where epk_id between 8000001 and 8100125;

insert into fl_prom_v2_ssa
select max(report_dt), epk_id, 0, 20000
from mis_data_payroll_m
where report_dt >= date '2024-01-01' and epk_id > 0
  and (epk_id + 3 * extract(year from report_dt)::int) % 17 < 3
group by epk_id, extract(year from report_dt);

insert into fl_prom_v2_ssa
select min(report_dt) + 1, epk_id, 20000, 0
from mis_data_payroll_m
where report_dt >= date '2024-01-01' and epk_id > 0
  and (epk_id + 5 * extract(year from report_dt)::int) % 13 < 3
group by epk_id, extract(year from report_dt);
'''


def run_sql(psql, extra_payroll='', verify_clients=False, *, last_month=date(2026, 11, 1)):
    report_start = f"date '{REPORT_START}'"
    commands = [
        'begin;', SETUP, extra_payroll,
        STAGE_SQL.format(schema='"pg_temp"') % {
            'tenure_start': f"date '{TENURE_START}'",
            'report_start': report_start,
            'period_end': f"date '{_next_month(last_month)}'",
        },
        MONTH_STATS_SQL + ';',
        DEMOGRAPHICS_SQL.format(schema='"pg_temp"'),
        YEAR_SQL.format(uzp_schema='"pg_temp"') % {
            'last_year': last_month.year,
            'last_month': last_month.month,
            'report_start': report_start,
            'period_end': f"date '{_next_month(last_month)}'",
        },
        "select 'REPORT_ROWS';", EXPORT_SQL + ';', "select 'REPORT_END';",
    ]
    if verify_clients:
        commands.append('''
            select json_agg(json_build_array(epk_id, year, category, quality_mask, payment_band))
            from portfolio_annual
            where epk_id in (101, 102, 109, 700) or epk_id between 113 and 140
                or epk_id between 600 and 630 or epk_id between 801 and 811 or epk_id between 901 and 927
        ;''')
    commands.append('rollback;')
    result = subprocess.run([*psql, '-qXAt', '-v', 'ON_ERROR_STOP=1'], input='\n'.join(commands),
                            text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    lines = result.stdout.splitlines()
    start = lines.index('REPORT_ROWS')
    end = lines.index('REPORT_END')
    data = _read_report_rows(line.split('|', 2) for line in lines[start + 1:end])
    return [*lines[:start], json.dumps(data, ensure_ascii=False), *lines[end + 1:]]


def check_company_structure(data):
    filters = [quality | payers for quality in range(128) for payers in (0, 128, 256, 512)]
    actual = {}
    org_counts = {}
    for year, category, first_year, first_category, category_2025, selected, structure in data['company_structure']:
        key = (year, category, first_year, first_category, category_2025, selected)
        assert key not in actual
        assert all(0 <= companies <= people for _, _, people, companies in structure)
        actual[key] = sum(people for _, _, people, _ in structure)
        org_counts[key] = sum(companies for _, _, _, companies in structure)
    ranked_counts = {}
    for *key, companies in data['top_companies']:
        assert companies == sorted(companies, key=lambda company: (-company[2], int(company[0])))
        assert all(isinstance(inn, str) and inn.isdecimal() for inn, _, _ in companies)
        assert len({int(inn) for inn, _, _ in companies}) == len(companies)
        assert sum(people for _, _, people in companies) <= actual[tuple(key)]
        ranked_counts[tuple(key)] = len(companies)
    assert ranked_counts == {key: min(count, 10) for key, count in org_counts.items() if count}
    expected = {}
    for year, category, first_year, first_category, _, category_2025, profile in data['cells']:
        for selected in filters:
            people = sum(count for mask, count in profile if mask & selected == selected)
            if people:
                expected[year, category, first_year, first_category, category_2025, selected] = people
    assert actual == expected


def check_company_profiles(data):
    profile = data['company_profiles']
    keys = set()
    sizes = Counter()
    recipients = Counter()
    groups = {}
    for year, mode, index, total, matched, parallel in profile['counts']:
        assert 0 <= parallel <= matched <= total and 2 * matched > total
        assert mode == 'short' or mode == 'shift' and not parallel
        assert (year, mode, index) not in keys
        keys.add((year, mode, index))
        _, _, company_type, segment, industry = profile['companies'][index]
        if company_type != 'standard':
            segment = industry = None
        bucket = year, mode, company_type, segment, industry
        sizes[bucket] += 1
        recipients[bucket] += matched
        groups.setdefault((year, mode), []).append((-matched, -Fraction(matched, total), index))
    assert all(entries == sorted(entries) for entries in groups.values())
    assert sizes == {tuple(row[:-2]): min(10, row[-2]) for row in profile['totals']}
    for *group, payer_count, matched_count in profile['totals']:
        bucket = tuple(group)
        if payer_count <= 10:
            assert matched_count == recipients[bucket]
        else:
            assert matched_count >= recipients[bucket] + payer_count - 10
    assert {index for _, _, index in keys} == set(range(len(profile['companies'])))
    assert len({int(identifier) for identifier, *_ in profile['companies']}) == len(profile['companies'])


def profile_results(lines, year):
    data = json.loads(lines[-1])
    check_company_profiles(data)
    profile = data['company_profiles']
    results = {}
    for row_year, mode, index, total, matched, parallel in profile['counts']:
        identifier, _, company_type, _, _ = profile['companies'][index]
        if row_year != year or not 9701 <= int(identifier) <= 9707:
            continue
        results[identifier, mode] = (company_type, total, matched, parallel)
    return results


def check_client_structure(data):
    expected = {
        (year, category, first_year, first_category, category_2025, mask): people
        for year, category, first_year, first_category, _, category_2025, profile in data['cells']
        for mask, people in profile
    }
    counts = {'age': {}, 'citizenship': {}, 'payment': {}}
    for year, category, first_year, first_category, category_2025, rows in data['client_structure']:
        for mask, attribute, value, people in rows:
            if attribute == 'age':
                assert value in {'15', '20', '30', '40', '50', '60', '70', '80'}
            if attribute == 'payment':
                assert value in {'0', '2500', '10000', '50000', '75000', '150000', '500000', '1000000'}
            key = year, category, first_year, first_category, category_2025, mask
            counts[attribute][key] = counts[attribute].get(key, 0) + people
    assert counts['citizenship'] == expected
    assert counts['payment'] == expected
    assert all(0 < people <= expected[key] for key, people in counts['age'].items())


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
    check_company_structure(data)
    check_client_structure(data)
    red_lines = run_sql(args.psql, EDGE_RED_TABLE, verify_clients=True)
    red_data = json.loads(red_lines[-2])
    assert red_data['changes'] == data['changes']
    assert [row[:6] for row in red_data['cells']] == [row[:6] for row in data['cells']]
    check_company_structure(red_data)
    check_client_structure(red_data)
    assert {(epk, year) for epk, year, _, mask, _ in json.loads(red_lines[-1]) if mask & 16} == {
        (101, 2024), (101, 2026), (113, 2026),
    }
    assert {(epk, year) for epk, year, _, mask, _ in json.loads(red_lines[-1]) if mask & 64} == {
        (101, 2024), (101, 2026), (102, 2026),
    }
    red_october = run_sql(args.psql, EDGE_RED_TABLE, verify_clients=True, last_month=date(2026, 10, 1))
    assert {(epk, year) for epk, year, _, mask, _ in json.loads(red_october[-1]) if mask & 16} == {
        (101, 2024), (113, 2026),
    }
    assert {(epk, year) for epk, year, _, mask, _ in json.loads(red_october[-1]) if mask & 64} == {
        (101, 2024), (102, 2026),
    }
    shift_lines = run_sql(args.psql, EDGE_SHIFT_PATTERNS, verify_clients=True)
    shifts = {(epk, year) for epk, year, _, mask, _ in json.loads(shift_lines[-1]) if epk >= 801 and mask & 32}
    assert shifts == {(801, 2025), (802, 2026), (803, 2026), (807, 2025), (808, 2025), (811, 2025)}
    shift_data = json.loads(shift_lines[-2])
    _check_balance(shift_data, 2026)
    check_company_structure(shift_data)
    check_client_structure(shift_data)
    shift_december = run_sql(args.psql, EDGE_SHIFT_PATTERNS, verify_clients=True, last_month=date(2026, 12, 1))
    assert {(epk, year) for epk, year, _, mask, _ in json.loads(shift_december[-1]) if epk >= 801 and mask & 32} == {
        *shifts, (804, 2026),
    }
    company_cases = json.loads(run_sql(args.psql, EDGE_COMPANIES)[-1])
    check_company_structure(company_cases)
    rare_structure = {
        (selected, segment, industry): (people, companies)
        for year, category, first_year, _, _, selected, structure in company_cases['company_structure']
        if (year, category, first_year) == (2026, 'rare:standard', 2026)
        for segment, industry, people, companies in structure
    }
    assert rare_structure[0, 'Средний бизнес', 'Производство'] == (3, 1)
    assert rare_structure[1, 'Средний бизнес', 'Производство'] == (1, 1)
    assert rare_structure[0, None, None] == (2, 1)
    assert (0, 'Крупный бизнес', 'Услуги') not in rare_structure
    assert (0, 'Микробизнес', 'Торговля') not in rare_structure
    rare_top = {mask: companies for year, category, first_year, _, _, mask, companies in company_cases['top_companies']
                if (year, category, first_year) == (2026, 'rare:standard', 2026)}
    assert ['555', 'Завод', 3] in rare_top[0] and ['777', None, 1] in rare_top[0]
    assert rare_top[1] == [['555', 'Завод', 1]]
    education = run_sql(args.psql, EDGE_EDUCATION, verify_clients=True)
    assert {(epk, category, band) for epk, _, category, _, band in json.loads(education[-1]) if epk >= 901} == {
        (901, 'rare:university', '2500'), (902, 'rare:university', '2500'), (903, 'rare:standard', '0'),
        (904, 'rare:university', '2500'), (906, 'rare:standard', '2500'),
        (907, 'rare:university', '2500'), (908, 'rare:university', '2500'),
    }
    april_before = lines[archive_months + 3].split('|')
    april_after = education[archive_months + 3].split('|')
    assert int(april_after[2]) - int(april_before[2]) == 7
    assert int(april_after[3]) - int(april_before[3]) == 24200
    payer_results = run_sql(args.psql, EDGE_PAYER_COUNTS, verify_clients=True)
    assert {(epk, year, category, mask & (128 | 256 | 512))
            for epk, year, category, mask, _ in json.loads(payer_results[-1]) if epk >= 921} == {
        (921, 2025, 'stable_8_9:standard', 128), (921, 2026, 'rare:standard', 128),
        (922, 2025, 'stable_10_plus:standard', 256),
        (923, 2025, 'rare:standard', 512), (924, 2025, 'other:standard', 512),
        (925, 2025, 'rare:standard', 0), (926, 2025, 'rare:standard', 128),
        (927, 2025, 'stable_8_9:standard', 128),
    }
    check_company_structure(json.loads(payer_results[-2]))
    timing = run_sql(args.psql, EDGE_RECIPIENT_TIMING, verify_clients=True)
    assert {(epk, year, category) for epk, year, category, _, _ in json.loads(timing[-1]) if epk >= 911} == {
        (911, 2025, 'stable_8_9:self_8788'), (912, 2025, 'new_active_short:self_89'),
        (913, 2025, 'new_active_long:self_89'), (914, 2025, 'rare:university'),
        (915, 2025, 'other:university'), (916, 2024, 'stable_8_9:self_89'),
        (916, 2025, 'rare:standard'), (917, 2026, 'undetermined:university'),
    }
    timing_data = json.loads(timing[-2])
    _check_balance(timing_data, 2026)
    check_company_structure(timing_data)
    check_client_structure(timing_data)
    assert any(row[:6] == [2025, 'rare:standard', 2024, 'stable_8_9:self_89', 1, 'rare:standard']
               for row in timing_data['cells'])
    assert all(category is None or ':' not in category for _, previous, current, _ in timing_data['changes']
               for category in (previous, current))
    ranking = json.loads(run_sql(args.psql, EDGE_COMPANY_RANKING)[-1])
    check_company_structure(ranking)
    rankings = {mask: companies for year, category, _, _, _, mask, companies in ranking['top_companies']
                if (year, category) == (2024, 'rare:standard')}
    assert rankings[0][0] == ['08201', 'Компания 1', 29]
    assert [int(company[0]) for company in rankings[0]] == list(range(8201, 8211))
    assert rankings[1] == [[str(8200 + number), f'Компания {number}', number] for number in range(12, 2, -1)]
    assert rankings[64] == rankings[65] == rankings[1]
    assert rankings[129] == rankings[1]
    check_company_profiles(ranking)
    profile = ranking['company_profiles']
    profile_ids = [int(profile['companies'][index][0]) for year, mode, index, *_ in profile['counts']
                   if year == 2024 and mode == 'short' and 8201 <= int(profile['companies'][index][0]) <= 8212]
    assert profile_ids == list(range(8201, 8211))
    assert [2024, 'short', 'standard', 'Малый бизнес', 'Услуги', 12, 318] in profile['totals']
    profiles = run_sql(args.psql, EDGE_COMPANY_PROFILES, last_month=date(2026, 12, 1))
    expected_profiles = {
        ('09701', 'short'): ('standard', 5, 3, 1), ('9703', 'shift'): ('standard', 3, 2, 0),
        ('9705', 'short'): ('university', 1, 1, 0), ('9706', 'short'): ('tik_cik', 1, 1, 0),
    }
    assert profile_results(profiles, 2026) == expected_profiles
    profiles_november = run_sql(args.psql, EDGE_COMPANY_PROFILES)
    expected_profiles.pop(('9703', 'shift'))
    expected_profiles['9707', 'short'] = ('standard', 3, 2, 0)
    november_profiles = profile_results(profiles_november, 2026)
    assert november_profiles == expected_profiles
    assert [key for key in november_profiles if key[0] in ('09701', '9707')] == [
        ('09701', 'short'), ('9707', 'short'),
    ]
    stable_base = json.loads(run_sql(args.psql, EDGE_STABLE_BASE, last_month=date(2026, 10, 1))[-1])['stable_base']
    companies = {(scope, org): (stable, total) for scope, org, _, stable, total in stable_base['companies']}
    assert companies['combined', '09911'] == (3, 5)
    assert ['combined', '09911', 'Тест А', 3, 5] in stable_base['companies']
    assert companies['2026', '09911'] == (2, 4)
    assert companies['combined', '9912'] == (2, 3)
    assert companies['2026', '9913'] == (4, 5)
    assert ['combined', None, 'Тестовый холдинг', 4, 7] in stable_base['holdings']
    assert ['2026', None, 'Тестовый холдинг', 2, 5] in stable_base['holdings']
    assert ['combined', 'Тестовый сегмент', 4] in stable_base['segments']
    assert ['2026', 'Тестовый сегмент', 2] in stable_base['segments']
    assert any(scope == '2026' and segment is None for scope, segment, _ in stable_base['segments'])
    assert ['combined', 'Тестовый транспорт', 4] in stable_base['industries']
    assert ['2026', 'Тестовый транспорт', 2] in stable_base['industries']
    coverage = {tuple(row[:4]): row[4:] for row in stable_base['coverage']}
    assert coverage['combined', 'holdings', 'segments', 'Тестовый сегмент'] == [4, 4, 4, 4]
    assert coverage['2026', 'holdings', 'segments', 'Тестовый сегмент'] == [2, 2, 2, 2]
    assert coverage['combined', 'companies', 'industries', 'Тестовый транспорт'] == [4, 4, 4, 4]
    assert ('combined', 'high_share', 'segments', 'Тестовый сегмент') not in coverage
    for scope in ('combined', '2026'):
        assert coverage[scope, 'holdings', 'industries', 'Тестовые рейтинги'] == [9, 19, 49, 49]
        assert coverage[scope, 'companies', 'industries', 'Тестовые рейтинги'] == [5, 15, 45, 95]
        assert coverage[scope, 'high_share', 'industries', 'Тестовые рейтинги'] == [8, 18, 48, 98]
        selected = [org for period, org, *_ in stable_base['high_share'] if period == scope]
        assert '9913' not in selected
        assert selected.index('9914') < selected.index('9915')
        assert len(selected) == 100
        assert sum(period == scope for period, *_ in stable_base['holdings']) == 50
        assert sum(period == scope for period, *_ in stable_base['companies']) == 100
    baseline = json.loads(run_sql(args.psql, last_month=date(2026, 10, 1))[-1])['stable_base']
    assert dict(stable_base['periods'])['combined'] - dict(baseline['periods'])['combined'] == 132
    assert dict(stable_base['periods'])['2026'] - dict(baseline['periods'])['2026'] == 130
    rzd = json.loads(run_sql(args.psql, EDGE_RZD, last_month=date(2026, 10, 1))[-1])['rzd']
    outcomes = {key: values for key, *values in rzd['totals']}
    assert rzd['period'] == [['2025-01-01', '2026-06-01', True]]
    assert outcomes == {
        'left': [3, 50000, 71],
        'stable_13_plus': [3, 100000, 41],
        'stable_10_12': [3, 80000, None],
        'months_6_9': [3, 90000, None],
        'uncertain': [2, 76000, None],
    }
    assert ['gosb', '8557', 'left', 1] in rzd['distributions']
    assert ['gosb', '9204', 'stable_13_plus', 2] in rzd['distributions']
    assert ['other_payer', 'yes', 'stable_13_plus', 1] in rzd['distributions']
    assert ['other_payer', 'no', 'left', 3] in rzd['distributions']
    assert ['gosb', '9207', 'months_6_9', 1] in rzd['distributions']
    for dimension in ('age', 'payment', 'gosb', 'other_payer'):
        for outcome in ('left', 'months_6_9', 'stable_10_12', 'stable_13_plus'):
            assert sum(people for key, _, group, people in rzd['distributions']
                       if key == dimension and group == outcome) == outcomes[outcome][0]
    assert all(group != 'uncertain' for _, _, group, _ in rzd['distributions'])
    rzd_november = json.loads(run_sql(args.psql, EDGE_RZD)[-1])['rzd']
    assert rzd_november == rzd
    rzd_april = json.loads(run_sql(args.psql, EDGE_RZD, last_month=date(2026, 4, 1))[-1])['rzd']
    assert rzd_april == {'period': [['2025-01-01', '2026-06-01', False]], 'totals': [], 'distributions': []}
    demographic_cases = json.loads(run_sql(args.psql, EDGE_DEMOGRAPHICS)[-1])
    check_client_structure(demographic_cases)
    rare_demographics = {
        (mask & 127, attribute, value): people
        for year, category, first_year, _, _, rows in demographic_cases['client_structure']
        if (year, category, first_year) == (2026, 'rare:standard', 2026)
        for mask, attribute, value, people in rows
    }
    assert {key: count for key, count in rare_demographics.items() if key[1] == 'age'} == {
        (0, 'age', '15'): 2, (1, 'age', '20'): 1, (0, 'age', '30'): 1, (0, 'age', '80'): 1,
    }
    assert {key: count for key, count in rare_demographics.items() if key[1] == 'citizenship' and key[2]} == {
        (0, 'citizenship', 'Россия'): 6, (1, 'citizenship', 'Казахстан'): 1,
    }
    assert any([128, 'age', '20', 1] in rows
               for year, category, first_year, _, _, rows in demographic_cases['client_structure']
               if (year, category, first_year) == (2024, 'rare:standard', 2024))
    october = json.loads(run_sql(args.psql, EDGE_DEMOGRAPHICS, last_month=date(2026, 10, 1))[-1])
    october_rare = next(rows for year, category, first_year, _, _, rows in october['client_structure']
                        if (year, category, first_year) == (2026, 'rare:standard', 2026))
    assert [129, 'age', '15', 1] in october_rare
    assert [129, 'age', '20', 1] not in october_rare
    payment_results = run_sql(args.psql, EDGE_PAYMENT_BANDS, verify_clients=True)
    check_client_structure(json.loads(payment_results[-2]))
    payment_bands = {epk: band for epk, _, _, _, band in json.loads(payment_results[-1]) if epk >= 600}
    expected_bands = ['0', '2500', '10000', '50000', '75000', '150000', '500000', '1000000']
    assert [payment_bands[epk] for epk in range(600, 614)] == [
        band for index in range(len(expected_bands) - 1) for band in expected_bands[index:index + 2]
    ]
    assert payment_bands[630] == '10000'
    expected = {
        (2024, 'rare:self_8788', 2024, 'rare:self_8788'),
        (2024, 'rare:university_self_employed', 2024, 'rare:university_self_employed'),
        (2024, 'new_active_long:standard', 2024, 'new_active_long:standard'),
        (2025, 'rare:standard', 2024, 'stable_8_9:standard'),
        (2025, 'new_active_short:standard', 2025, 'new_active_short:standard'),
        (2025, 'other:standard', 2025, 'other:standard'),
        (2026, 'stable_8_9:standard', 2024, 'rare:university'),
        (2026, 'stable_8_9:standard', 2024, 'stable_8_9:standard'),
        (2026, 'undetermined:standard', 2026, 'undetermined:standard'),
    }
    assert expected <= {tuple(row[:4]) for row in data['cells']}, data['cells']
    transitions = {tuple(row[:6]) for row in data['cells']}
    assert (2025, 'rare:standard', 2024, 'stable_8_9:standard', 1, 'rare:standard') in transitions
    assert (2026, 'stable_8_9:standard', 2024, 'stable_8_9:standard', 1, 'rare:standard') in transitions
    assert (2026, 'stable_8_9:standard', 2024, 'rare:university', 1, None) in transitions
    expectations = {
        (113, 2026, 'stable_8_9:tik_cik', 8), (114, 2026, 'stable_8_9:standard', 8), (115, 2026, 'stable_8_9:tik_cik', 8),
        (116, 2026, 'rare:university_tik_cik', 0), (117, 2026, 'stable_10_plus:standard', 8),
        (118, 2026, 'stable_8_9:university', 0), (119, 2026, 'stable_8_9:university', 0),
        (120, 2024, 'stable_8_9:standard', 14), (120, 2025, 'stable_8_9:standard', 6), (120, 2026, 'rare:standard', 7),
        (121, 2026, 'new_active_short:standard', 0), (122, 2026, 'new_active_short:standard', 1),
        (123, 2026, 'new_active_long:standard', 0), (124, 2026, 'rare:standard', 0), (125, 2026, 'undetermined:university', 0),
        (126, 2026, 'undetermined:standard', 8),
        (127, 2024, 'new_active_short:standard', 2), (128, 2024, 'new_active_short:standard', 0),
        (109, 2024, 'other:standard', 0), (130, 2026, 'rare:standard', 0), (131, 2026, 'new_active_short:standard', 0),
        (132, 2026, 'new_active_long:standard', 0), (133, 2026, 'other:standard', 0), (134, 2025, 'other:standard', 0),
        (135, 2024, 'new_active_long:standard', 0), (136, 2025, 'rare:standard', 0),
        (137, 2026, 'stable_8_9:university', 8), (138, 2026, 'stable_8_9:standard', 8),
        (139, 2026, 'rare:university', 0), (140, 2026, 'rare:standard', 0),
    }
    clients = {(epk, year, category, mask & 31) for epk, year, category, mask, _ in json.loads(lines[-1])}
    assert expectations <= clients, expectations - clients
    assert all(year >= REPORT_START.year and client != 129 for client, year, _, _ in clients)
    assert all(year >= REPORT_START.year and first_year >= REPORT_START.year
               for year, _, first_year, *_ in data['cells'])
    with tempfile.TemporaryDirectory() as output:
        report_data = dict(ranking, through='2026-11')
        report = write_report(report_data, Path(output) / 'portfolio.html')
        html = report.read_text(encoding='utf-8')
        assert '"changes":' in html and 'ИНН' not in html
        with patch('portfolio.REPORT_COMPRESSION_THRESHOLD', 0):
            packed = write_report(report_data, Path(output) / 'compressed.html').read_text(encoding='utf-8')
        payload = re.search(r'data-compression="gzip">(.*?)</script>', packed)[1]
        assert json.loads(gzip.decompress(b64decode(payload))) == report_data
        details = _DetailBlocks()
        with details.file, patch('portfolio.DETAIL_BLOCK_BYTES', 1):
            entries = [('company_structure', ranking['company_structure'][0])]
            first_cohort = entries[0][1][:5]
            clients = next(row for row in ranking['client_structure'] if row[:5] == first_cohort)
            entries.append(('client_structure', clients))
            cohort = json.dumps(first_cohort, separators=(',', ':'), ensure_ascii=False)
            stream = _read_report_rows(((section, cohort, json.dumps(row)) for section, row in entries), details)
            report = write_report(dict(stream, through='2026-11'), Path(output) / 'stream.html').read_text(encoding='utf-8')
            blocks = re.findall(r'id="portfolio-detail-\d+">(.*?)</script>', report)
            assert stream['detail_index'] == {cohort: [0, 1]}
            assert len(blocks) == len(entries)
            for block, (section, row) in zip(blocks, entries):
                packed = json.loads(gzip.decompress(b64decode(block)))
                assert packed['cohorts'] == [first_cohort]
                [[cohort_index, kind, mask, encoded]] = packed['rows']
                is_client_detail = section == 'client_structure'
                assert (cohort_index, DETAIL_SECTIONS[kind], mask) == (0, section, 0 if is_client_detail else row[5])
                start = 1 if is_client_detail else 0
                assert [[*values[:start], *(packed['labels'][value] for value in values[start:start + 2]),
                         *values[start + 2:]] for values in encoded] == row[-1]
    print('Проверены ФОТ, группы, баланс, детализация, фильтры и профиль компаний.')
    if args.report:
        lines = run_sql(args.psql, DEMO_PAYROLL)
        demo = json.loads(lines[-1])
        _check_balance(demo, 2026)
        check_company_structure(demo)
        check_client_structure(demo)
        check_company_profiles(demo)
        print(write_report(dict(demo, through='2026-11', synthetic=True,
                                tenure_history_from=TENURE_START.strftime('%Y-%m'), missing_tenure_months=[]), args.report))


if __name__ == '__main__':
    main()
