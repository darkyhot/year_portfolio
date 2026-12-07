create temp table portfolio_annual on commit drop as
with totals as (
    select epk_id, extract(year from month_start)::int as year, count(*) as active_months,
        min(extract(month from month_start))::int as first_month,
        bool_or(extract(month from month_start) = 11) as november,
        bool_or(extract(month from month_start) = 12) as december,
        bool_or(student) as student, bool_or(self_8788) as self_8788,
        bool_or(self_89) as self_89, bool_or(other_code) as other_code
    from portfolio_monthly
    group by epk_id, extract(year from month_start)
), history as (
    select t.*, min(year) over (partition by epk_id) as first_year
    from totals t
), groups as (
    select *, case
        when not other_code and student and (self_8788 or self_89) then 'mixed_special'
        when not other_code and student then 'student'
        when not other_code and self_8788 then 'self_8788'
        when not other_code and self_89 then 'self_89'
        when active_months >= 8 then 'stable'
        when year = first_year and first_month = 12 then 'new_dec'
        when year = first_year and first_month = 11 then 'new_nov'
        when year = first_year and first_month between 6 and 10 then 'new_summer_autumn'
        when year = %(last_year)s and active_months + 12 - %(last_month)s >= 8 then 'undetermined'
        when first_month < 11 and november and december then 'active_year_end'
        when active_months <= 2 then 'rare'
        else 'other'
    end as category
    from history
)
select g.epk_id, g.year, g.active_months, g.category, g.first_year,
    first_value(g.category) over (partition by g.epk_id order by g.year) as first_category,
    max(case when g.year = 2025 then g.category end) over (partition by g.epk_id) as category_2025
from groups g;

with cells as (
    select year, category, first_year, first_category,
        case when year >= 2025 then category_2025 end as category_2025, count(*) as people
    from portfolio_annual
    group by year, category, first_year, first_category, case when year >= 2025 then category_2025 end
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
    'cells', coalesce((select json_agg(json_build_array(year, category, first_year, first_category, people, category_2025)
        order by year, category, first_year, first_category, category_2025) from cells), '[]'::json),
    'changes', coalesce((select json_agg(json_build_array(year, from_category, to_category, people)
        order by year, from_category, to_category) from changes), '[]'::json)
);
