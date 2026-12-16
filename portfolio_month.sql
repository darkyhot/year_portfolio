-- Один проход по ведомостям за весь период. Во временной таблице остаются
-- агрегаты по клиенту и отчётной дате, включая ФОТ без идентификатора клиента.
create temp table portfolio_orgs (
    org bigint,
    inn text,
    segment_name text,
    industry_name text,
    company_name text,
    holding_name text,
    military boolean
) on commit drop;

insert into portfolio_orgs (org, inn, segment_name, industry_name, company_name, holding_name, military)
select org, inn, segment_name, industry_name, company_name, holding_name, military
from (
    select U&"\0069nn"::bigint as org,
        btrim(U&"\0069nn"::text) as inn,
        nullif(btrim(segment_name), '') as segment_name,
        nullif(btrim(industry_name), '') as industry_name,
        nullif(btrim(company_name), '') as company_name,
        nullif(btrim(reference_holding_name), '') as holding_name,
        -- Исключение из порога выплат учитывает отметку на любой записи плательщика.
        bool_or(reference_holding_name = 'МИНОБОРОНЫ') over (partition by U&"\0069nn"::bigint) as military,
        row_number() over (
            partition by U&"\0069nn"::bigint
            order by case when report_id is null then 0 else 1 end desc,
                is_parent desc nulls last,
                epk_create_dttm asc nulls last,
                epk_id desc nulls last
        ) as position
    from {schema}.uzp_data_epk_consolidation
    where U&"\0069nn" is not null and U&"\0069nn"::bigint <> 0
) ranked
where position = 1;

analyze portfolio_orgs;

create temp table portfolio_org_flags (
    org bigint,
    university boolean,
    tik_cik boolean,
    exempt boolean
) on commit drop;

insert into portfolio_org_flags (org, university, tik_cik, exempt)
select org, bool_or(university) as university, bool_or(tik_cik) as tik_cik, bool_or(exempt) as exempt
from (
    select U&"\0069nn"::bigint as org, false as university, false as tik_cik, true as exempt
    from {schema}.uzp_dim_education_organization
    union all
    select org, false, false, true from portfolio_orgs where military
    union all
    select U&"\0069nn"::bigint, group_id in (3, 4, 5, 6), group_id = 7, false
    from {schema}.uzp_dim_type_inn_np_nfl
    where group_id in (3, 4, 5, 6, 7)
) sources
group by org;

analyze portfolio_org_flags;

create temp table portfolio_rows (
    epk_id bigint,
    report_dt date,
    month_start date,
    university boolean,
    non_university boolean,
    self_8788 boolean,
    self_89 boolean,
    other_code boolean,
    self_outside_university boolean,
    other_outside_university boolean,
    tik_cik boolean,
    non_tik_cik boolean,
    min_payer bigint,
    max_payer bigint,
    three_payers boolean,
    payment_orgs bigint[],
    portfolio_amt numeric,
    gph_amt numeric,
    fot_amt numeric,
    rzd_amt numeric,
    rzd_gosb bigint
) on commit drop;

insert into portfolio_rows (
    epk_id, report_dt, month_start, university, non_university, self_8788, self_89, other_code,
    self_outside_university, other_outside_university, tik_cik, non_tik_cik, min_payer, max_payer,
    three_payers, payment_orgs, portfolio_amt, gph_amt, fot_amt, rzd_amt, rzd_gosb
)
with org_totals as (
    select epk_id, report_dt, gosb, org,
        sum(amt) filter (where relevant and is_portfolio_enrollment) as portfolio_net,
        sum(amt) filter (where relevant and is_fot_enrollment) as fot_net,
        sum(amt) filter (where relevant and amt > 0 and stipend) as stipend_amt,
        sum(amt) filter (where relevant and amt > 0 and not stipend and is_portfolio_enrollment) as other_portfolio_amt,
        sum(amt) filter (where relevant and amt > 0 and not stipend and is_fot_enrollment) as other_fot_amt,
        sum(amt) filter (where relevant and amt > 0 and is_portfolio_enrollment and enrollment_type = 49) as gph_amt,
        count(*) filter (where relevant and amt > 0 and is_portfolio_enrollment and enrollment_type in (87, 88)) > 0 as self_8788,
        count(*) filter (where relevant and amt > 0 and is_portfolio_enrollment and enrollment_type = 89) > 0 as self_89,
        count(*) filter (where relevant and amt > 0 and is_portfolio_enrollment and enrollment_type not in (2, 87, 88, 89)) > 0 as other_code
    from (
        select p.epk_id, p.report_dt, p.gosb, p.org, p.enrollment_type, p.amt,
            d.is_portfolio_enrollment, d.is_fot_enrollment, d.enrollment_type_id = 2 as stipend,
            ((p.report_dt >= date '2023-11-01' and p.report_dt < %(report_start)s
                    or (p.enrollment_kind_descr = 'Основные' and p.market_share_flag_name <> 'ИП 1 чел.'))
                and p.org not in ('7707083893', '-1')
                and (p.org <> '0' or p.agrmnt_num = 'Единичное платежное поручение')) as relevant
        from (
            select m.epk_id, m.report_dt, m.enrollment_type, m.amt, m.agrmnt_num,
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
            from {schema}.mis_data_payroll_m m
            where m.report_dt >= %(tenure_start)s and m.report_dt < %(period_end)s
        ) p
        left join {schema}.uzp_dim_enrollment_type d
            on p.enrollment_type = d.enrollment_type_id
    ) classified
    group by epk_id, report_dt, gosb, org
), org_eligibility as (
    select q.*, q.report_dt >= %(report_start)s as report_period,
        coalesce(q.portfolio_net > 2500, false) or coalesce(s.exempt, false) as take_portfolio,
        coalesce(q.fot_net > 2500, false) or coalesce(s.exempt, false) as take_fot,
        coalesce(s.university, false) as university,
        coalesce(s.tik_cik, false) as tik_cik
    from org_totals q
    left join portfolio_org_flags s on s.org = q.org::bigint
), qualified as (
    select epk_id, report_dt, report_period, org::bigint as org, gosb, university, tik_cik,
        take_portfolio and self_8788 as self_8788, take_portfolio and self_89 as self_89,
        stipend_amt is not null or (take_portfolio and other_code) as other_code,
        coalesce(stipend_amt, 0) + case when take_portfolio then coalesce(other_portfolio_amt, 0) else 0 end as portfolio_amt,
        case when report_period and take_portfolio then gph_amt end as gph_amt,
        case when report_period then nullif(coalesce(stipend_amt, 0)
            + case when take_fot then coalesce(other_fot_amt, 0) else 0 end, 0) end as fot_amt
    from org_eligibility
), prepared as (
    select case when portfolio_amt > 0 then epk_id end as epk_id,
        case when report_period and portfolio_amt > 0 and epk_id is not null and org > 0 then org end as org,
        report_dt, report_period, gosb, university, tik_cik, self_8788, self_89, other_code, portfolio_amt, gph_amt, fot_amt
    from qualified
), by_org as (
    select epk_id, report_dt, org,
        bool_or(university and portfolio_amt > 0) as university,
        bool_or(report_period and not university and portfolio_amt > 0) as non_university,
        bool_or(self_8788 and report_period) as self_8788,
        bool_or(self_89 and report_period) as self_89,
        bool_or(other_code and report_period) as other_code,
        bool_or(report_period and not university and (self_8788 or self_89)) as self_outside_university,
        bool_or(report_period and not university and other_code) as other_outside_university,
        bool_or(tik_cik and portfolio_amt > 0) as tik_cik,
        bool_or(report_period and not tik_cik and portfolio_amt > 0) as non_tik_cik,
        sum(portfolio_amt) filter (where report_period) as portfolio_amt,
        sum(gph_amt) as gph_amt, sum(fot_amt) as fot_amt,
        -- Сравниваем сначала сумму, затем меньший код ГОСБ без сортировки всех групп плательщиков.
        (-(max(array[portfolio_amt, -gosb::numeric]) filter (where org = 7708503727 and gosb > 0))[2])::bigint as rzd_gosb
    from prepared
    group by epk_id, report_dt, org
)
select epk_id, report_dt,
    date_trunc('month', report_dt)::date as month_start,
    bool_or(university) as university,
    bool_or(non_university) as non_university,
    bool_or(self_8788) as self_8788,
    bool_or(self_89) as self_89,
    bool_or(other_code) as other_code,
    bool_or(self_outside_university) as self_outside_university,
    bool_or(other_outside_university) as other_outside_university,
    bool_or(tik_cik) as tik_cik,
    bool_or(non_tik_cik) as non_tik_cik,
    min(org) as min_payer,
    max(org) as max_payer,
    count(org) >= 3 as three_payers,
    array_agg(org order by portfolio_amt desc, org) filter (where org is not null) as payment_orgs,
    sum(portfolio_amt) as portfolio_amt,
    sum(gph_amt) as gph_amt, sum(fot_amt) as fot_amt,
    sum(portfolio_amt) filter (where org = 7708503727) as rzd_amt,
    max(rzd_gosb) as rzd_gosb
from by_org
-- Дата остаётся видимой в проверке покрытия даже при отсутствии подходящих выплат.
group by epk_id, report_dt;
