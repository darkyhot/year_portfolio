-- Один закрытый календарный месяц ведомостей.
create temp table portfolio_rows on commit drop as
with prepared as (
    select m.report_dt, m.epk_id, m.enrollment_type, m.amt, m.agrmnt_num,
        m.enrollment_kind_descr, m.market_share_flag_name,
        case
            when m.sys_tb_id = 38 then 9038
            when m.sys_gosb_id = 1009 then 8557
            when m.sys_gosb_id = 0 and m.sys_tb_id = 40 then 9040
            when m.segment_name in ('СКБ-Средние', 'СКБ-Прочее', 'СКБ-Крупные', 'Средний бизнес',
                'Крупный бизнес', 'ККСБ - прочие', 'ККСБ - Прочие') and m.sys_gosb_id = 8591 then 8646
            else m.sys_gosb_id
        end as gosb,
        case when m.U&"\0069nn" = 'Не определено' then '0' else m.U&"\0069nn" end as org
    from s_grnplm_ld_salesntwrk_data_r1.uzp_data_payroll_m m
    where m.report_dt >= %(month_start)s and m.report_dt < %(month_end)s
), exceptions as (
    select U&"\0069nn"::bigint as org from s_grnplm_ld_salesntwrk_data_r1.uzp_dim_education_organization
    union
    select U&"\0069nn"::bigint from s_grnplm_ld_salesntwrk_data_r1.uzp_data_epk_consolidation
    where reference_holding_name = 'МИНОБОРОНЫ'
), tik_cik_orgs as (
    select distinct U&"\0069nn"::bigint as org
    from s_grnplm_ld_salesntwrk_data_r1.uzp_dim_type_inn_np_nfl
    where group_id = 7
), classified as (
    select p.*, d.enrollment_type_id, d.is_portfolio_enrollment, d.is_fot_enrollment,
        e.org is not null as no_threshold,
        t.org is not null as tik_cik,
        ((p.report_dt >= date '2023-11-01' and p.report_dt < date '2024-01-01'
                or (p.enrollment_kind_descr = 'Основные' and p.market_share_flag_name <> 'ИП 1 чел.'))
            and p.org not in ('7707083893', '-1')
            and (p.org <> '0' or p.agrmnt_num = 'Единичное платежное поручение')) as relevant
    from prepared p
    left join s_grnplm_ld_salesntwrk_data_r1.uzp_dim_enrollment_type d
        on p.enrollment_type = d.enrollment_type_id
    left join exceptions e on e.org = p.org::bigint
    left join tik_cik_orgs t on %(report_month)s and t.org = p.org::bigint
), totals as (
    select c.*,
        sum(case when relevant and is_portfolio_enrollment then amt else 0 end) over w as portfolio_amt,
        sum(case when relevant and is_fot_enrollment then amt else 0 end) over w as fot_amt
    from classified c
    window w as (partition by report_dt, epk_id, gosb, org)
)
select report_dt, epk_id, enrollment_type, amt, tik_cik,
    (relevant and amt > 0 and (enrollment_type_id = 2 or
        (is_portfolio_enrollment and (portfolio_amt > 2500 or no_threshold)))) is_client,
    (%(report_month)s and relevant and amt > 0 and (enrollment_type_id = 2 or
        (is_fot_enrollment and (fot_amt > 2500 or no_threshold)))) is_fot
from totals;

insert into portfolio_monthly
select epk_id, %(month_start)s,
    bool_or(enrollment_type = 2),
    bool_or(enrollment_type in (87, 88)),
    bool_or(enrollment_type = 89),
    bool_or(enrollment_type not in (2, 87, 88, 89) or enrollment_type is null),
    bool_or(tik_cik), bool_or(not tik_cik),
    sum(amt), sum(case when enrollment_type = 49 then amt else 0 end)
from portfolio_rows
where %(report_month)s and is_client and epk_id is not null
group by epk_id;

insert into portfolio_tenure_monthly
select distinct epk_id, %(month_start)s
from portfolio_rows
where not %(report_month)s and is_client and epk_id is not null;

select count(distinct report_dt), count(distinct epk_id) filter (where is_client),
    sum(amt) filter (where is_fot)
from portfolio_rows;
