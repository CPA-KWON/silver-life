-- 공공데이터 강좌(서울시 공공서비스예약 · 전국평생학습강좌표준데이터)를
-- 기존 읽기 전용 프로그램 목록(welfare_programs)에 함께 담기 위한 칸 추가.
-- 기존 85개 복지관 프로그램·50플러스 강좌·관심 저장·읽기 권한(RLS)은 그대로 둔다.
-- 여러 번 실행해도 안전하다(if not exists).
begin;
alter table public.welfare_programs
 add column if not exists source_url text,
 add column if not exists source_verified_at timestamptz,
 add column if not exists source_status text,
 add column if not exists registration_starts_on date,
 add column if not exists registration_ends_on date,
 add column if not exists program_ends_on date,
 add column if not exists contact_phone text,
 add column if not exists preparations text,
 add column if not exists location_is_offsite boolean,
 -- 공공데이터가 준 강좌 장소 좌표(시설 이름으로 좌표를 못 찾을 때만 앱이 사용)
 add column if not exists lat double precision,
 add column if not exists lng double precision,
 -- 서울 자치구 이름(예: '동작구'). 구청용 통계와 지역 필터에 사용
 add column if not exists district text,
 -- 대상이나 강좌명에 어르신·시니어·중장년이 명시된 강좌
 add column if not exists senior_focused boolean;
alter table public.welfare_programs drop constraint if exists welfare_programs_lat_range;
alter table public.welfare_programs add constraint welfare_programs_lat_range
 check (lat is null or lat between 33 and 39);
alter table public.welfare_programs drop constraint if exists welfare_programs_lng_range;
alter table public.welfare_programs add constraint welfare_programs_lng_range
 check (lng is null or lng between 124 and 132);
notify pgrst, 'reload schema';
commit;
