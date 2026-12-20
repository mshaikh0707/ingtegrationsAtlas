select layer,count(*),count(version) v,count(evidence_id) ev from integration group by 1;
select type,category,count(*) from use_case group by 1,2 order by 3 desc;
select (select count(*) from field_mapping) maps,(select count(*) from evidence) ev,(select count(*) from product) products;
select method,count(*),count(*) filter (where confidence<1) unsure from product_alias group by 1;
select product,platform,category,integrations,use_cases from v_coverage where is_focus order by 1,3;
