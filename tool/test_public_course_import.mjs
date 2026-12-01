// PGLITE_MODULE=/path/to/@electric-sql/pglite/dist/index.js node tool/test_public_course_import.mjs
import {readFile} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
import assert from 'node:assert/strict';
const {PGlite}=await import(process.env.PGLITE_MODULE??'@electric-sql/pglite');
const db=new PGlite();
const legacy=await readFile('supabase/welfare_programs.sql','utf8');
await db.exec(legacy.slice(legacy.indexOf('create table'),legacy.indexOf('alter table')));
await db.exec(`create role authenticated; alter table welfare_programs enable row level security;
grant select on welfare_programs to authenticated;
create policy public_read on welfare_programs for select to authenticated using(true);
insert into welfare_programs(facility_name,source,source_id,title,note) values('상도종합사회복지관','sangdo',1,'스마트폰 기초','수동 편집 보존');`);
// The committed import file must apply cleanly and twice (same IDs).
const sql=await readFile('supabase/import_public_courses_20261201.sql','utf8');
await db.exec(sql);
const first=(await db.query(`select id,source,source_id from welfare_programs order by id`)).rows;
await db.exec(sql);
assert.deepEqual((await db.query(`select id,source,source_id from welfare_programs order by id`)).rows,first);
const counts=Object.fromEntries((await db.query(`select source,count(*)::int n from welfare_programs group by source`)).rows.map(r=>[r.source,r.n]));
assert.equal(counts.sangdo,1);assert(counts.seoul_yeyak>0);assert(counts.lftm_std>0);
assert.equal((await db.query(`select note from welfare_programs where source='sangdo'`)).rows[0].note,'수동 편집 보존');
// Every yeyak link stays on the official reservation site; coordinates are in Korea.
assert.equal((await db.query(`select count(*)::int n from welfare_programs where source='seoul_yeyak' and source_url is not null and source_url not like 'https://yeyak.seoul.go.kr/%'`)).rows[0].n,0);
assert.equal((await db.query(`select count(*)::int n from welfare_programs where lat is not null and (lat not between 33 and 39 or lng not between 124 and 132)`)).rows[0].n,0);
// No instructor names are imported.
const data=JSON.parse(await readFile('data/public_courses_20261201.json','utf8'));
assert(!JSON.stringify(data.programs).includes('instrctrNm'));
// A smaller snapshot closes missing public courses but never touches 복지관 rows.
const small={...data,programs:data.programs.filter(r=>r.source==='lftm_std').slice(0,3)};
const tmp='/tmp/silverlife_course_small.json';
await (await import('node:fs/promises')).writeFile(tmp,JSON.stringify(small));
execFileSync('python3',['tool/prepare_public_course_import.py','--data',tmp,'--output','/tmp/silverlife_course_small.sql']);
await db.exec(await readFile('/tmp/silverlife_course_small.sql','utf8'));
const open=(await db.query(`select source,count(*)::int n from welfare_programs where coalesce(source_status,'open')<>'closed' group by source order by source`)).rows;
assert.deepEqual(open,[{source:'lftm_std',n:3},{source:'sangdo',n:1}]);
assert.equal((await db.query('select count(*)::int n from welfare_programs')).rows[0].n,first.length,'closing never deletes rows');
// Users can only read.
await db.exec('set role authenticated');
for(const q of [`insert into welfare_programs(facility_name,source,source_id,title) values('가짜','seoul_yeyak',1,'가짜')`,`update welfare_programs set title='변조'`,`delete from welfare_programs`]){
 let denied=false;try{await db.exec(q);}catch{denied=true;}assert(denied,q);
}
await db.close();
console.log(`PASS public courses: ${counts.seoul_yeyak} 서울 공공예약 + ${counts.lftm_std} 평생학습, idempotent, closes missing only, 복지관 rows kept, read-only RLS`);
