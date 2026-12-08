-- Один проход по ведомостям за весь период. Во временной таблице остаются
-- агрегаты по клиенту и отчётной дате, включая ФОТ без идентификатора клиента.
create temp table portfolio_rows on commit drop as
with exceptions as (
    select U&"\0069nn"::bigint as org from s_grnplm_ld_salesntwrk_data_r1.uzp_dim_education_organization
    union
    select U&"\0069nn"::bigint from s_grnplm_ld_salesntwrk_data_r1.uzp_data_epk_consolidation
    where reference_holding_name = 'МИНОБОРОНЫ'
), tik_cik_orgs as (
    select distinct U&"\0069nn"::bigint as org
    from s_grnplm_ld_salesntwrk_data_r1.uzp_dim_type_inn_np_nfl
    where group_id = 7
), org_totals as (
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
            from s_grnplm_ld_salesntwrk_data_r1.uzp_data_payroll_m m
            where m.report_dt >= %(tenure_start)s and m.report_dt < %(period_end)s
        ) p
        left join s_grnplm_ld_salesntwrk_data_r1.uzp_dim_enrollment_type d
            on p.enrollment_type = d.enrollment_type_id
    ) classified
    group by epk_id, report_dt, gosb, org
), org_eligibility as (
    select q.*, q.report_dt >= %(report_start)s as report_period,
        coalesce(q.portfolio_net > 2500, false) or e.org is not null as take_portfolio,
        coalesce(q.fot_net > 2500, false) or e.org is not null as take_fot,
        t.org is not null as tik_cik
    from org_totals q
    left join exceptions e on e.org = q.org::bigint
    left join tik_cik_orgs t on q.report_dt >= %(report_start)s and t.org = q.org::bigint
), qualified as (
    select epk_id, report_dt, report_period, tik_cik, stipend_amt is not null as student,
        take_portfolio and self_8788 as self_8788, take_portfolio and self_89 as self_89,
        take_portfolio and other_code as other_code,
        coalesce(stipend_amt, 0) + case when take_portfolio then coalesce(other_portfolio_amt, 0) else 0 end as portfolio_amt,
        case when report_period and take_portfolio then gph_amt end as gph_amt,
        case when report_period then nullif(coalesce(stipend_amt, 0)
            + case when take_fot then coalesce(other_fot_amt, 0) else 0 end, 0) end as fot_amt
    from org_eligibility
)
select case when portfolio_amt > 0 then epk_id end as epk_id, report_dt,
    date_trunc('month', report_dt)::date as month_start,
    bool_or(student and report_period) as student,
    bool_or(self_8788 and report_period) as self_8788,
    bool_or(self_89 and report_period) as self_89,
    bool_or(other_code and report_period) as other_code,
    bool_or(tik_cik and portfolio_amt > 0) as tik_cik,
    bool_or(report_period and not tik_cik and portfolio_amt > 0) as non_tik_cik,
    sum(portfolio_amt) filter (where report_period) as portfolio_amt,
    sum(gph_amt) as gph_amt, sum(fot_amt) as fot_amt
from qualified
-- Дата остаётся видимой в проверке покрытия даже при отсутствии подходящих выплат.
group by case when portfolio_amt > 0 then epk_id end, report_dt;
