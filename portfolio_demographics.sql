-- Материализованная таблица уже содержит записи с открытой датой окончания.
create temp table portfolio_demographics (
    epk_id bigint,
    citizenship text,
    birth_date date,
    actual_from timestamp
) on commit drop;

insert into portfolio_demographics (epk_id, citizenship, birth_date, actual_from)
select epk_id::bigint as epk_id,
    nullif(btrim(cmpn_ctzshp_cntry_name), '') as citizenship,
    birth_dt::date as birth_date, row_actual_from::timestamp as actual_from
from {schema}.yva_etl_epk_campaign_daily_r_materialized
where current_date >= row_actual_from::date
  and epk_id is not null;

analyze portfolio_demographics;
