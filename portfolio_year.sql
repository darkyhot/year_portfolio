create temp table portfolio_annual on commit drop as
with totals as (
    select epk_id, extract(year from month_start)::int as year, count(*) as active_months,
        min(extract(month from month_start))::int as first_month,
        max(extract(month from month_start))::int as last_active_month,
        (array_agg(payment_org order by report_dt desc))[1] as payment_org,
        bool_or(university) and count(*) filter (where non_university) < 8 as is_university,
        bool_or(tik_cik) and count(*) filter (where non_tik_cik) < 8 as is_tik_cik,
        bool_or(self_8788) as self_8788,
        bool_or(self_89) as self_89, bool_or(other_code) as other_code,
        bool_or(self_outside_university) as self_outside_university,
        bool_or(other_outside_university) as other_outside_university,
        sum(portfolio_amt) as portfolio_amt, sum(gph_amt) as gph_amt
    from portfolio_rows
    where epk_id is not null and month_start >= %(report_start)s
    group by epk_id, extract(year from month_start)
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
        when h.active_months >= 8 then 'stable'
        when year = first_year and last_active_month = period_end_month
            and h.active_months <= 2 and first_month >= period_end_month - 1 then 'new_active_short'
        when year = first_year and last_active_month = period_end_month
            and h.active_months >= 3 and last_active_month - first_month + 1 - h.active_months <= 1 then 'new_active_long'
        when year = %(last_year)s and h.active_months + 12 - %(last_month)s >= 8 then 'undetermined'
        when h.active_months <= 2 then 'rare'
        else 'other'
    end as category,
    -- Биты: 1 — ГПХ, 2 — стаж 1+, 4 — стаж 2+, 8 — регулярность.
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
)
select g.epk_id, g.year, g.category, g.first_year, g.quality_mask, g.payment_org, g.period_end_month,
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
from groups g
window w as (partition by g.epk_id order by g.year);

analyze portfolio_annual;

with employer_profiles as (
    select year, category, first_year, first_category, category_2025, quality_mask, payment_org, count(*) as people
    from portfolio_annual
    group by year, category, first_year, first_category, category_2025, quality_mask, payment_org
), profile_counts as (
    select year, category, first_year, first_category, category_2025, quality_mask, sum(people)::bigint as people
    from employer_profiles
    group by year, category, first_year, first_category, category_2025, quality_mask
), cells as (
    select year, category, first_year, first_category, category_2025,
        sum(people)::bigint as people, json_agg(json_build_array(quality_mask, people) order by quality_mask) as profile
    from profile_counts
    group by year, category, first_year, first_category, category_2025
), employers_by_filter as (
    select year, category, first_year, first_category, category_2025, payment_org, filter.mask,
        sum(people)::bigint as people
    from employer_profiles
    join generate_series(0, 15) as filter(mask) on (quality_mask & filter.mask) = filter.mask
    group by year, category, first_year, first_category, category_2025, payment_org, filter.mask
), structure_counts as (
    select year, category, first_year, first_category, category_2025, mask, segment_name, industry_name,
        sum(people)::bigint as people, count(payment_org) as companies
    from employers_by_filter
    left join portfolio_orgs on org = payment_org
    group by year, category, first_year, first_category, category_2025, mask, segment_name, industry_name
), company_structure as (
    select year, category, first_year, first_category, category_2025, mask,
        json_agg(json_build_array(segment_name, industry_name, people, companies)
            order by segment_name, industry_name) as structure
    from structure_counts
    group by year, category, first_year, first_category, category_2025, mask
), latest_demographics as (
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
), changes as (
    select a.year + 1 as year, a.category as from_category, b.category as to_category, count(*) as people
    from portfolio_annual a
    left join portfolio_annual b on b.epk_id = a.epk_id and b.year = a.year + 1
    where a.year < %(last_year)s
    group by a.year + 1, a.category, b.category
    union all
    select b.year, null, b.category, count(*)
    from portfolio_annual b
    left join portfolio_annual a on a.epk_id = b.epk_id and a.year = b.year - 1
    where b.year > 2024 and a.epk_id is null
    group by b.year, b.category
)
select json_build_object(
    'cells', coalesce((select json_agg(json_build_array(year, category, first_year, first_category, people, category_2025, profile)
        order by year, category, first_year, first_category, category_2025) from cells), '[]'::json),
    'changes', coalesce((select json_agg(json_build_array(year, from_category, to_category, people)
        order by year, from_category, to_category) from changes), '[]'::json),
    'company_structure', coalesce((select json_agg(json_build_array(year, category, first_year, first_category, category_2025, mask, structure)
        order by year, category, first_year, first_category, category_2025, mask) from company_structure), '[]'::json),
    'client_structure', coalesce((select json_agg(json_build_array(year, category, first_year, first_category, category_2025, structure)
        order by year, category, first_year, first_category, category_2025) from client_structure), '[]'::json)
);
