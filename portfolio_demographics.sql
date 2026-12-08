-- Сначала копируем нужные поля внешней витрины. Соединения выполняются по временной таблице.
create temp table portfolio_demographics on commit drop as
select epk_id::bigint as epk_id,
    nullif(btrim(cmpn_ctzshp_cntry_name), '') as citizenship,
    birth_dt::date as birth_date, row_actual_from::timestamp as actual_from
from {schema}.yva_etl_epk_campaign_daily_r
where row_actual_to = '9999-12-31'
  and current_date >= row_actual_from::date
  and epk_id is not null;

analyze portfolio_demographics;
