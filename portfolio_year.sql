create temp table portfolio_annual on commit drop as
with totals as (
    select epk_id, extract(year from month_start)::int as year, count(*) as active_months,
        min(extract(month from month_start))::int as first_month,
        max(extract(month from month_start))::int as last_active_month,
        bool_or(student) as student, bool_or(self_8788) as self_8788,
        bool_or(self_89) as self_89, bool_or(other_code) as other_code,
        bool_or(tik_cik) as tik_cik,
        count(*) filter (where non_tik_cik) as non_tik_months,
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
        when tik_cik and non_tik_months < 8 and student then 'student_tik_cik'
        when tik_cik and non_tik_months < 8 then 'tik_cik'
        when not other_code and student and (self_8788 or self_89) then 'mixed_special'
        when not other_code and student then 'student'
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
select g.epk_id, g.year, g.category, g.first_year, g.quality_mask,
    first_value(g.category) over w as first_category,
    max(case when g.year = 2025 then g.category end) over (partition by g.epk_id) as category_2025
from groups g
window w as (partition by g.epk_id order by g.year);

with profile_counts as (
    select year, category, first_year, first_category,
        case when year >= 2025 then category_2025 end as category_2025, quality_mask, count(*) as people
    from portfolio_annual
    group by year, category, first_year, first_category, case when year >= 2025 then category_2025 end, quality_mask
), cells as (
    select year, category, first_year, first_category, category_2025,
        sum(people)::bigint as people, json_agg(json_build_array(quality_mask, people) order by quality_mask) as profile
    from profile_counts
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
        order by year, from_category, to_category) from changes), '[]'::json)
);
