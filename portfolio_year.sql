-- @stage Годовые траектории и признаки клиентов
-- Календарей за 12 месяцев не больше 4096. Ищем два цикла один раз для каждого календаря.
create temp table portfolio_shift_patterns (
    closed_months integer,
    payment_months integer
) on commit drop;

insert into portfolio_shift_patterns (closed_months, payment_months)
with shift_cycles as (
    select 2 * cycle_length as months, bit_or(1 << month_index) as payment_months
    from generate_series(2, 6) as cycle(cycle_length)
    join generate_series(1, 5) as paid(paid_months) on paid_months < cycle_length
    join generate_series(0, 5) as offset_in_cycle(phase) on phase < cycle_length
    join generate_series(0, 11) as calendar(month_index) on month_index < 2 * cycle_length
    where mod(month_index + phase, cycle_length) < paid_months
    group by cycle_length, paid_months, phase
)
select distinct closed_months, calendar.payment_months
from generate_series(4, 12) as report(closed_months)
join generate_series(1, 4095) as calendar(payment_months) on calendar.payment_months < (1 << closed_months)
join shift_cycles as cycles on cycles.months <= closed_months
join generate_series(0, 8) as positions(start_month) on start_month + cycles.months <= closed_months
    and ((calendar.payment_months >> start_month) & ((1 << cycles.months) - 1)) = cycles.payment_months
where closed_months in (12, %(last_month)s);

analyze portfolio_shift_patterns;

create temp table portfolio_annual (
    epk_id bigint,
    year integer,
    category text,
    time_category text,
    first_year integer,
    quality_mask integer,
    payment_org bigint,
    period_end_month integer,
    payment_band text,
    first_category text,
    category_2025 text
) on commit drop;

insert into portfolio_annual (epk_id, year, category, time_category, first_year, quality_mask, payment_org, period_end_month, payment_band, first_category, category_2025)
with totals as (
    select epk_id, year, count(*) as active_months,
        min(extract(month from month_start))::int as first_month,
        max(extract(month from month_start))::int as last_active_month,
        bit_or(1 << (extract(month from month_start)::int - 1)) as payment_months,
        (array_agg(payment_orgs[1] order by report_dt desc))[1] as payment_org,
        bool_or(university) and count(*) filter (where non_university) < 8 as is_university,
        bool_or(tik_cik) and count(*) filter (where non_tik_cik) < 8 as is_tik_cik,
        bool_or(self_8788) as self_8788,
        bool_or(self_89) as self_89, bool_or(other_code) as other_code,
        bool_or(self_outside_university) as self_outside_university,
        bool_or(other_outside_university) as other_outside_university,
        sum(portfolio_amt) as portfolio_amt, sum(gph_amt) as gph_amt,
        -- Третий ИНН виден в одном месяце или среди месячных границ между минимумом и максимумом года.
        case
            when min(min_payer) is null then 0
            when min(min_payer) = max(max_payer) then 128
            when bool_or(three_payers or min_payer not in (year_min_payer, year_max_payer)
                                     or max_payer not in (year_min_payer, year_max_payer)) then 512
            else 256
        end as payer_mask
    from (
        select p.*, extract(year from month_start)::int as year,
            min(min_payer) over payer_year as year_min_payer,
            max(max_payer) over payer_year as year_max_payer
        from portfolio_rows p
        where epk_id is not null and month_start >= %(report_start)s
        window payer_year as (partition by epk_id, extract(year from month_start)::int)
    ) months
    group by epk_id, year
), tenure_inputs as (
    select epk_id, year, active_months from totals
    union all
    select epk_id, extract(year from month_start)::int as year, count(distinct month_start) as active_months
    from portfolio_rows
    where epk_id is not null and month_start < %(report_start)s
    group by epk_id, extract(year from month_start)
), tenure as (
    select epk_id, year,
        lag(year) over w = year - 1 and lag(active_months) over w >= 8 as tenure_one,
        lag(year, 2) over w = year - 2 and lag(active_months, 2) over w >= 8 as eligible_two_years_ago
    from tenure_inputs
    window w as (partition by epk_id order by year)
), rolling as (
    select epk_id, count(*) as active_months,
        max(month_no) - min(month_no) + 1 - count(*) as missing_months
    from (
        select epk_id, extract(year from month_start)::int * 12 + extract(month from month_start)::int as month_no
        from portfolio_rows
        where %(last_month)s < 12
          and epk_id is not null and month_start >= %(report_start)s
          and month_start >= make_date(%(last_year)s, %(last_month)s, 1) - interval '11 months'
    ) months
    group by epk_id
), history as (
    select t.*, min(t.year) over (partition by t.epk_id) as first_year,
        case when t.year = %(last_year)s then %(last_month)s else 12 end as period_end_month,
        q.tenure_one, q.eligible_two_years_ago
    from totals t
    join tenure q on q.epk_id = t.epk_id and q.year = t.year
), groups as (
    select h.*, case
        when is_university and is_tik_cik then 'university_tik_cik'
        when is_tik_cik then 'tik_cik'
        when is_university and self_outside_university and not other_outside_university then 'university_self_employed'
        when is_university then 'university'
        when not other_code and self_8788 then 'self_8788'
        when not other_code and self_89 then 'self_89'
        else 'standard'
    end as recipient_type,
    case
        when h.active_months >= 10 then 'stable_10_plus'
        when h.active_months >= 8 then 'stable_8_9'
        when year = first_year and last_active_month = period_end_month
            and h.active_months <= 2 and first_month >= period_end_month - 1 then 'new_active_short'
        when year = first_year and last_active_month = period_end_month
            and h.active_months >= 3 and last_active_month - first_month + 1 - h.active_months <= 1 then 'new_active_long'
        when year = %(last_year)s and h.active_months + 12 - %(last_month)s >= 8 then 'undetermined'
        when h.active_months <= 2 then 'rare'
        else 'other'
    end as time_category,
    -- Биты: 1 — ГПХ, 2 — стаж 1+, 4 — стаж 2+, 8 — регулярность,
    -- 16 — Красная таблица, 32 — Вахтовик, 64 — Красная таблица пересечение.
    -- 128, 256, 512 — один, два или три и более ИНН соответственно.
    (case when gph_amt * 5 > portfolio_amt * 4 then 1 else 0 end
        + case when tenure_one then 2 else 0 end
        + case when tenure_one and eligible_two_years_ago then 4 else 0 end
        + case when (
            case when year = %(last_year)s and %(last_month)s < 12
                then r.active_months >= 8 and r.missing_months <= 1
                else h.active_months >= 8 and last_active_month - first_month + 1 - h.active_months <= 1
            end
        ) then 8 else 0 end) as quality_mask
    from history h
    left join rolling r on r.epk_id = h.epk_id and h.year = %(last_year)s
), categories as (
    select g.*, time_category || ':' || recipient_type as category
    from groups g
), red_table as (
    select extract(year from report_dt)::int as year, epk_id, bit_or(red_mask) as red_mask
    from (
        select report_dt, epk_id, case
            when previous_fot > 0 and current_fot = 0 then 16
            when previous_fot = 0 and current_fot > 0 then 64
            else 0
        end as red_mask
        from (
            select report_dt, epk_id,
                coalesce(sum(amt_fot_prm), 0) as previous_fot,
                coalesce(sum(amt_fot_tm), 0) as current_fot
            from {uzp_schema}.fl_prom_v2_ssa
            where report_dt >= %(report_start)s and report_dt < %(period_end)s
              and epk_id is not null
            group by report_dt, epk_id
        ) by_date
    ) red_flags
    where red_mask <> 0
    group by extract(year from report_dt), epk_id
)
select g.epk_id, g.year, g.category, g.time_category, g.first_year,
    g.quality_mask + g.payer_mask + coalesce(red.red_mask, 0)
        + case when shift_patterns.payment_months is not null then 32 else 0 end as quality_mask,
    g.payment_org, g.period_end_month,
    case
        when g.portfolio_amt < 2500 * g.active_months then '0'
        when g.portfolio_amt < 10000 * g.active_months then '2500'
        when g.portfolio_amt < 50000 * g.active_months then '10000'
        when g.portfolio_amt < 75000 * g.active_months then '50000'
        when g.portfolio_amt < 150000 * g.active_months then '75000'
        when g.portfolio_amt < 500000 * g.active_months then '150000'
        when g.portfolio_amt < 1000000 * g.active_months then '500000'
        else '1000000'
    end as payment_band,
    first_value(g.category) over w as first_category,
    case when g.year >= 2025 then
        max(case when g.year = 2025 then g.category end) over (partition by g.epk_id)
    end as category_2025
from categories g
left join red_table red on red.epk_id = g.epk_id and red.year = g.year
left join portfolio_shift_patterns shift_patterns on shift_patterns.closed_months = g.period_end_month
    and shift_patterns.payment_months = g.payment_months
window w as (partition by g.epk_id order by g.year);

analyze portfolio_annual;

-- @stage Агрегаты клиентов по последнему плательщику
create temp table portfolio_export (
    cohort text,
    section text,
    position bigint,
    payload text
) on commit drop;

create temp table portfolio_employer_profiles (
    payment_org bigint,
    year integer,
    category text,
    first_year integer,
    first_category text,
    category_2025 text,
    quality_mask integer,
    people bigint
) on commit drop;

insert into portfolio_employer_profiles (payment_org, year, category, first_year, first_category, category_2025, quality_mask, people)
select payment_org, year, category, first_year, first_category, category_2025, quality_mask, count(*) as people
from portfolio_annual
group by payment_org, year, category, first_year, first_category, category_2025, quality_mask;

analyze portfolio_employer_profiles;

insert into portfolio_export
with profile_counts as (
    select year, category, first_year, first_category, category_2025, quality_mask, sum(people)::bigint as people
    from portfolio_employer_profiles
    group by year, category, first_year, first_category, category_2025, quality_mask
), cells as (
    select year, category, first_year, first_category, category_2025,
        sum(people)::bigint as people, json_agg(json_build_array(quality_mask, people) order by quality_mask) as profile
    from profile_counts
    group by year, category, first_year, first_category, category_2025
)
select ''::text as cohort, 'cells' as section,
    row_number() over (order by year, category, first_year, first_category, category_2025) as position,
    json_build_array(year, category, first_year, first_category, people, category_2025, profile)::text as payload
from cells;

create temp table portfolio_cohorts (
    cohort_id bigint,
    year integer,
    category text,
    first_year integer,
    first_category text,
    category_2025 text,
    cohort text
) on commit drop;

insert into portfolio_cohorts (cohort_id, year, category, first_year, first_category, category_2025, cohort)
select row_number() over (order by year, category, first_year, first_category, category_2025) as cohort_id,
    groups.*, json_build_array(year, category, first_year, first_category, category_2025)::text as cohort
from (
    select distinct year, category, first_year, first_category, category_2025
    from portfolio_employer_profiles
) groups;

analyze portfolio_cohorts;

-- @stage Фильтры по составу компаний
-- Сопоставляем маски один раз, чтобы большой набор организаций соединять по равенству.
create temp table portfolio_filter_masks (
    quality_mask integer,
    mask integer
) on commit drop;

insert into portfolio_filter_masks (quality_mask, mask)
with masks as (
    select flags.mask | payer.mask as mask
    from generate_series(0, 127) flags(mask)
    cross join (values (0), (128), (256), (512)) payer(mask)
)
select quality.mask as quality_mask, filter.mask
from masks quality
join masks filter on (quality.mask & filter.mask) = filter.mask;

analyze portfolio_filter_masks;

create temp table portfolio_filtered_employers (
    payment_org bigint,
    cohort_id bigint,
    mask integer,
    people bigint
) on commit drop;

insert into portfolio_filtered_employers (payment_org, cohort_id, mask, people)
select p.payment_org, cohort.cohort_id, f.mask, sum(p.people)::bigint as people
from portfolio_employer_profiles p
join portfolio_cohorts cohort on cohort.year = p.year and cohort.category = p.category
    and cohort.first_year = p.first_year and cohort.first_category = p.first_category
    and coalesce(cohort.category_2025, '') = coalesce(p.category_2025, '')
join portfolio_filter_masks f on f.quality_mask = p.quality_mask
group by p.payment_org, cohort.cohort_id, f.mask;

analyze portfolio_filtered_employers;
drop table portfolio_employer_profiles;

-- @stage Сегменты, отрасли и топ-10 в карточках
insert into portfolio_export
with structure_counts as (
    select e.cohort_id, e.mask, o.segment_name, o.industry_name,
        sum(e.people)::bigint as people, count(e.payment_org) as companies
    from portfolio_filtered_employers e
    left join portfolio_orgs o on o.org = e.payment_org
    group by e.cohort_id, e.mask, o.segment_name, o.industry_name
), company_structure as (
    select cohort_id, mask,
        json_agg(json_build_array(segment_name, industry_name, people, companies)
            order by segment_name, industry_name) as structure
    from structure_counts
    group by cohort_id, mask
), ranked_companies as (
    select e.*, row_number() over (
        partition by cohort_id, mask
        order by people desc, payment_org
    ) as position
    from portfolio_filtered_employers e
    where payment_org is not null
), top_companies as (
    select r.cohort_id, r.mask,
        json_agg(json_build_array(coalesce(o.inn, r.payment_org::text), o.company_name, r.people)
            order by r.position) as companies
    from ranked_companies r
    left join portfolio_orgs o on o.org = r.payment_org
    where r.position <= 10
    group by r.cohort_id, r.mask
)
select c.cohort, 'company_structure', s.mask,
    json_build_array(c.year, c.category, c.first_year, c.first_category, c.category_2025, s.mask, s.structure)::text
from company_structure s
join portfolio_cohorts c on c.cohort_id = s.cohort_id
union all
select c.cohort, 'top_companies', t.mask,
    json_build_array(c.year, c.category, c.first_year, c.first_category, c.category_2025, t.mask, t.companies)::text
from top_companies t
join portfolio_cohorts c on c.cohort_id = t.cohort_id
union all
select '', 'segment_names', 0, to_json(segment_name)::text
from (select distinct segment_name from structure_counts where segment_name is not null) names;

drop table portfolio_filtered_employers;
drop table portfolio_cohorts;
drop table portfolio_filter_masks;

-- @stage Возраст, гражданство и выплаты
insert into portfolio_export
with latest_demographics as (
    select epk_id, citizenship, birth_date
    from (
        select d.*, row_number() over (
            partition by d.epk_id
            order by d.actual_from desc, (d.birth_date is not null and d.citizenship is not null) desc,
                d.birth_date nulls last, d.citizenship nulls last
        ) as position
        from portfolio_demographics d
        join (select epk_id from portfolio_annual group by epk_id) clients on clients.epk_id = d.epk_id
    ) ranked
    where position = 1
), client_attributes as (
    select a.year, a.category, a.first_year, a.first_category, a.category_2025, a.quality_mask,
        d.citizenship, a.payment_band,
        extract(year from age(
            make_date(a.year, a.period_end_month, 1) + interval '1 month' - interval '1 day', d.birth_date
        ))::int as age_years
    from portfolio_annual a
    left join latest_demographics d on d.epk_id = a.epk_id
), attribute_counts as (
    select year, category, first_year, first_category, category_2025, quality_mask, attribute, value, count(*) as people
    from client_attributes
    cross join lateral (values
        ('citizenship', citizenship),
        ('payment', payment_band),
        ('age', case
            when age_years between 15 and 19 then '15'
            when age_years = 90 then '80'
            when age_years between 20 and 89 then (age_years / 10 * 10)::text
        end)
    ) attributes(attribute, value)
    where attribute = 'citizenship' or value is not null
    group by year, category, first_year, first_category, category_2025, quality_mask, attribute, value
), client_structure as (
    select year, category, first_year, first_category, category_2025,
        json_agg(json_build_array(quality_mask, attribute, value, people)
            order by quality_mask, attribute, value) as structure
    from attribute_counts
    group by year, category, first_year, first_category, category_2025
)
select json_build_array(year, category, first_year, first_category, category_2025)::text, 'client_structure', 0,
    json_build_array(year, category, first_year, first_category, category_2025, structure)::text
from client_structure;

-- @stage Профиль компаний по всем плательщикам
create temp table portfolio_client_payer_years (
    epk_id bigint,
    year integer,
    org bigint,
    active_months smallint,
    payment_months integer,
    paid_elsewhere boolean
) on commit drop;

insert into portfolio_client_payer_years (epk_id, year, org, active_months, payment_months, paid_elsewhere)
select p.epk_id, extract(year from p.month_start)::int, payer.org,
    count(*)::smallint,
    bit_or(1 << (extract(month from p.month_start)::int - 1)),
    bool_or(p.min_payer <> p.max_payer)
from portfolio_rows p
cross join lateral unnest(p.payment_orgs) payer(org)
where p.month_start >= %(report_start)s and p.epk_id is not null and p.payment_orgs is not null
group by p.epk_id, extract(year from p.month_start)::int, payer.org;

analyze portfolio_client_payer_years;

insert into portfolio_export
with payer_counts as (
    select p.year, p.org, count(*) as recipients,
        count(*) filter (where p.active_months <= 2) as short_recipients,
        count(*) filter (where p.active_months <= 2 and p.paid_elsewhere) as short_paid_elsewhere,
        count(*) filter (where shifts.payment_months is not null) as shift_recipients
    from portfolio_client_payer_years p
    left join portfolio_shift_patterns shifts
        on shifts.closed_months = case when p.year = %(last_year)s then %(last_month)s else 12 end
        and shifts.payment_months = p.payment_months
    group by p.year, p.org
), company_profiles as (
    select p.year, p.org, p.recipients, m.mode, m.matched,
        case when m.mode = 'short' then p.short_paid_elsewhere else 0 end as paid_elsewhere,
        m.matched::numeric(60, 40) / p.recipients as ratio,
        case when f.university then 'university' when f.tik_cik then 'tik_cik' else 'standard' end as company_type,
        case when not coalesce(f.university or f.tik_cik, false) then o.segment_name end as segment,
        case when not coalesce(f.university or f.tik_cik, false) then o.industry_name end as industry
    from payer_counts p
    cross join lateral (values ('short', p.short_recipients), ('shift', p.shift_recipients)) m(mode, matched)
    left join portfolio_orgs o on o.org = p.org
    left join portfolio_org_flags f on f.org = p.org
    where m.matched > p.recipients / 2
), profile_ranked as (
    -- Любой фильтр по сегменту и отрасли выбирает целые группы. Достаточно первых 10 из каждой.
    select p.*, count(*) over bucket as company_count, (sum(matched) over bucket)::bigint as matched_count,
        row_number() over (bucket order by matched desc, ratio desc, org) as position
    from company_profiles p
    window bucket as (partition by year, mode, company_type, segment, industry)
), profile_companies as (
    select ids.org, row_number() over (order by ids.org) - 1 as company_index,
        coalesce(o.inn, ids.org::text) as identifier, o.company_name, o.segment_name, o.industry_name,
        case when f.university then 'university' when f.tik_cik then 'tik_cik' else 'standard' end as company_type
    from (select distinct org from profile_ranked where position <= 10) ids
    left join portfolio_orgs o on o.org = ids.org
    left join portfolio_org_flags f on f.org = ids.org
)
select '', 'profile_companies', company_index,
    json_build_array(identifier, company_name, company_type, segment_name, industry_name)::text
from profile_companies
union all
select '', 'profile_counts', row_number() over (order by p.year, p.mode, p.matched desc, p.ratio desc, p.org),
    json_build_array(p.year, p.mode, c.company_index, p.recipients, p.matched, p.paid_elsewhere)::text
from profile_ranked p
join profile_companies c on c.org = p.org
where p.position <= 10
union all
select '', 'profile_totals', row_number() over (order by year, mode, company_type, segment, industry),
    json_build_array(year, mode, company_type, segment, industry, company_count, matched_count)::text
from profile_ranked
where position = 1;

-- @stage Анализ постоянной базы
insert into portfolio_export
with payer_periods as (
    select epk_id, org,
        bool_or(active_months >= 10) as stable,
        bool_or(year = 2026) as paid_2026,
        bool_or(year = 2026 and active_months >= 10) as stable_2026
    from portfolio_client_payer_years
    where year in (2025, 2026)
    group by epk_id, org
), company_periods as (
    select org, count(*) as recipients, count(*) filter (where stable) as stable,
        count(*) filter (where paid_2026) as recipients_2026,
        count(*) filter (where stable_2026) as stable_2026
    from payer_periods
    group by org
), company_counts as (
    select org, period.scope, period.recipients, period.stable
    from company_periods p
    cross join lateral (values
        ('combined', p.recipients, p.stable), ('2026', p.recipients_2026, p.stable_2026)
    ) period(scope, recipients, stable)
    where period.stable > 0
), company_ranks as (
    select c.*, 'stable_companies' as section,
        row_number() over (partition by scope order by stable desc, recipients desc, org) as position
    from company_counts c
    union all
    select c.*, 'stable_high_share',
        row_number() over (partition by scope order by recipients desc, stable desc, org)
    from company_counts c
    where stable::numeric * 5 > recipients::numeric * 4
), stable_members as (
    select p.epk_id, g.section, g.name, bool_or(p.stable_2026) as stable_2026
    from payer_periods p
    left join portfolio_orgs o on o.org = p.org
    cross join lateral (values
        ('stable_periods', null::text),
        ('stable_holdings', o.holding_name),
        ('stable_segments', o.segment_name),
        ('stable_industries', o.industry_name)
    ) g(section, name)
    where p.stable and (g.section <> 'stable_holdings' or g.name is not null)
    group by p.epk_id, g.section, g.name
), group_counts as (
    select section, name, count(*) as stable, count(*) filter (where stable_2026) as stable_2026
    from stable_members
    group by section, name
), group_ranks as (
    select scope, section, name, period.stable,
        row_number() over (partition by scope, section order by period.stable desc, name nulls last) as position
    from group_counts g
    cross join lateral (values ('combined', g.stable), ('2026', g.stable_2026)) period(scope, stable)
    where g.section <> 'stable_periods' and period.stable > 0
), holding_members as (
    select h.name, p.epk_id, bool_or(p.paid_2026) as paid_2026
    from payer_periods p
    join portfolio_orgs o on o.org = p.org
    join (select distinct name from group_ranks where section = 'stable_holdings' and position <= 50) h
        on h.name = o.holding_name
    group by h.name, p.epk_id
), holding_totals as (
    select name, count(*) as recipients, count(*) filter (where paid_2026) as recipients_2026
    from holding_members
    group by name
), top_ranks as (
    select org, scope, section, position
    from company_ranks
    where position <= 100
    union all
    select o.org, g.scope, g.section, g.position
    from group_ranks g
    join portfolio_orgs o on o.holding_name = g.name
    where g.section = 'stable_holdings' and g.position <= 50
), top_payers as (
    select org,
        min(position) filter (where section = 'stable_holdings' and scope = 'combined') as holdings,
        min(position) filter (where section = 'stable_holdings' and scope = '2026') as holdings_2026,
        min(position) filter (where section = 'stable_companies' and scope = 'combined') as companies,
        min(position) filter (where section = 'stable_companies' and scope = '2026') as companies_2026,
        min(position) filter (where section = 'stable_high_share' and scope = 'combined') as high_share,
        min(position) filter (where section = 'stable_high_share' and scope = '2026') as high_share_2026
    from top_ranks
    group by org
), top_members as (
    -- У клиента внутри категории берём лучшее место среди его стабильных плательщиков.
    select p.epk_id, d.dimension, d.name,
        min(r.holdings) as holdings,
        min(r.holdings_2026) filter (where p.stable_2026) as holdings_2026,
        min(r.companies) as companies,
        min(r.companies_2026) filter (where p.stable_2026) as companies_2026,
        min(r.high_share) as high_share,
        min(r.high_share_2026) filter (where p.stable_2026) as high_share_2026
    from payer_periods p
    join top_payers r on r.org = p.org
    left join portfolio_orgs o on o.org = p.org
    cross join lateral (values ('segments', o.segment_name), ('industries', o.industry_name)) d(dimension, name)
    where p.stable
    group by p.epk_id, d.dimension, d.name
), top_coverage as (
    select r.scope, r.mode, m.dimension, m.name,
        count(*) filter (where r.position <= 10) as top_10,
        count(*) filter (where r.position <= 20) as top_20,
        count(*) filter (where r.position <= 50) as top_50,
        count(*) as top_100
    from top_members m
    cross join lateral (values
        ('combined', 'holdings', m.holdings), ('2026', 'holdings', m.holdings_2026),
        ('combined', 'companies', m.companies), ('2026', 'companies', m.companies_2026),
        ('combined', 'high_share', m.high_share), ('2026', 'high_share', m.high_share_2026)
    ) r(scope, mode, position)
    where r.position is not null
    group by r.scope, r.mode, m.dimension, m.name
), summary as (
    select coalesce(max(stable), 0) as stable, coalesce(max(stable_2026), 0) as stable_2026
    from group_counts
    where section = 'stable_periods'
)
select '', r.section, row_number() over (partition by r.section order by r.scope, r.position),
    json_build_array(r.scope, coalesce(o.inn, r.org::text), o.company_name, r.stable, r.recipients)::text
from company_ranks r
left join portfolio_orgs o on o.org = r.org
where r.position <= 100
union all
select '', g.section, row_number() over (partition by g.section order by g.scope, g.position),
    case when g.section = 'stable_holdings' then
        json_build_array(g.scope, null::text, g.name, g.stable,
            case when g.scope = '2026' then h.recipients_2026 else h.recipients end)
        else json_build_array(g.scope, g.name, g.stable)
    end::text
from group_ranks g
left join holding_totals h on g.section = 'stable_holdings' and h.name = g.name
where g.section <> 'stable_holdings' or g.position <= 50
union all
select '', 'stable_periods', period.position,
    json_build_array(period.scope, period.stable)::text
from summary s
cross join lateral (values ('combined', 1, s.stable), ('2026', 2, s.stable_2026)) period(scope, position, stable)
union all
select '', 'stable_coverage', 0,
    json_build_array(scope, mode, dimension, name, top_10, top_20, top_50, top_100)::text
from top_coverage;

drop table portfolio_client_payer_years;

-- @stage Разбор РЖД
insert into portfolio_export
with report as (
    select date '2025-01-01' as first_month,
        date '2026-06-01' as last_month,
        make_date(%(last_year)s, %(last_month)s, 1) >= date '2026-06-01' as closed
), histories as (
    select p.epk_id, count(*) as active_months, avg(p.rzd_amt) as payment,
        bool_or(p.month_start = r.last_month) as active_at_end,
        bool_or(p.min_payer <> p.max_payer) as other_payer,
        (array_agg(p.rzd_gosb order by p.month_start desc)
            filter (where p.rzd_gosb is not null))[1] as gosb
    from portfolio_rows p
    cross join report r
    where r.closed and p.rzd_amt is not null and p.epk_id is not null
        and p.month_start between r.first_month and r.last_month
    group by p.epk_id
), cohorts as (
    select h.*, case
        when h.active_months >= 13 then 'stable_13_plus'
        when h.active_months >= 10 then 'stable_10_12'
        when h.active_months >= 6 then 'months_6_9'
        when not h.active_at_end then 'left'
        else 'uncertain'
    end as outcome
    from histories h
), demographics as (
    select epk_id, birth_date
    from (
        select d.epk_id, d.birth_date,
            row_number() over (
                partition by d.epk_id
                order by d.actual_from desc, (d.birth_date is not null and d.citizenship is not null) desc,
                    d.birth_date nulls last, d.citizenship nulls last
            ) as position
        from portfolio_demographics d
        join cohorts c on c.epk_id = d.epk_id and c.outcome <> 'uncertain'
    ) ranked
    where position = 1
), attributes as (
    select c.outcome, c.payment, c.gosb, c.other_payer,
        extract(year from age(
            (r.last_month + interval '1 month' - interval '1 day')::date, d.birth_date
        ))::int as age_years
    from cohorts c
    cross join report r
    left join demographics d on d.epk_id = c.epk_id
), totals as (
    select outcome, count(*) as people,
        percentile_cont(0.5) within group (order by payment) as median_payment,
        percentile_cont(0.5) within group (order by case when age_years between 15 and 90 then age_years end) as median_age
    from attributes
    group by outcome
), distributions as (
    select a.outcome, metric.dimension, coalesce(metric.value, 'unknown') as value, count(*) as people
    from attributes a
    cross join lateral (values
        ('age', case
            when age_years between 15 and 19 then '15'
            when age_years = 90 then '80'
            when age_years between 20 and 89 then (age_years / 10 * 10)::text
        end),
        ('payment', case
            when payment < 50000 then '0'
            when payment < 75000 then '50000'
            when payment < 100000 then '75000'
            when payment < 150000 then '100000'
            when payment < 200000 then '150000'
            else '200000'
        end),
        ('gosb', gosb::text),
        ('other_payer', case when other_payer then 'yes' when other_payer is false then 'no' end)
    ) metric(dimension, value)
    where a.outcome <> 'uncertain'
    group by a.outcome, metric.dimension, coalesce(metric.value, 'unknown')
)
select '', 'rzd_period', 1, json_build_array(first_month, last_month, closed)::text
from report
union all
select '', 'rzd_totals', row_number() over (order by outcome),
    json_build_array(outcome, people, median_payment, median_age)::text
from totals
union all
select '', 'rzd_distributions', row_number() over (order by dimension, value, outcome),
    json_build_array(dimension, value, outcome, people)::text
from distributions;

-- @stage Сводка переходов между годами
insert into portfolio_export
with changes as (
    select a.year + 1 as year, a.time_category as from_category, b.time_category as to_category, count(*) as people
    from portfolio_annual a
    left join portfolio_annual b on b.epk_id = a.epk_id and b.year = a.year + 1
    where a.year < %(last_year)s
    group by a.year + 1, a.time_category, b.time_category
    union all
    select b.year, null, b.time_category, count(*)
    from portfolio_annual b
    left join portfolio_annual a on a.epk_id = b.epk_id and a.year = b.year - 1
    where b.year > 2024 and a.epk_id is null
    group by b.year, b.time_category
)
select '', 'changes', row_number() over (order by year, from_category, to_category),
    json_build_array(year, from_category, to_category, people)::text
from changes;
