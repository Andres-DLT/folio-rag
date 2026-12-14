-- Folio: esquema para Supabase. Ejecuta este archivo completo en el SQL Editor del proyecto.
-- Es idempotente: si ya tenías una versión anterior, vuelve a ejecutarlo para actualizarla.
create extension if not exists vector with schema extensions;

create table if not exists public.folio_fragmentos (
  doc_id text not null,
  ordinal integer not null,
  nombre text not null,
  pagina integer not null,
  texto text not null,
  embedding extensions.vector(1536) not null,
  primary key (doc_id, ordinal)
);
alter table public.folio_fragmentos add column if not exists seccion text;
alter table public.folio_fragmentos add column if not exists creado timestamptz not null default now();
-- Búsqueda de texto completo en español para la parte léxica de la búsqueda híbrida.
alter table public.folio_fragmentos add column if not exists fts tsvector
  generated always as (to_tsvector('spanish'::regconfig, coalesce(seccion, '') || ' ' || texto)) stored;
create index if not exists folio_fragmentos_fts on public.folio_fragmentos using gin (fts);
create index if not exists folio_fragmentos_creado on public.folio_fragmentos (creado);

alter table public.folio_fragmentos enable row level security;
revoke all on public.folio_fragmentos from anon, authenticated, public;
grant select, insert, delete on public.folio_fragmentos to service_role;

create or replace function public.folio_existe(documento text)
returns boolean language sql stable set search_path = '' as $$
  select exists(select 1 from public.folio_fragmentos where doc_id = documento);
$$;

create or replace function public.folio_guardar(filas jsonb)
returns void language sql set search_path = '' as $$
  insert into public.folio_fragmentos (doc_id, ordinal, nombre, pagina, seccion, texto, embedding)
  select doc_id, ordinal, nombre, pagina, seccion, texto, embedding::text::extensions.vector
  from jsonb_to_recordset(filas) as f(doc_id text, ordinal int, nombre text, pagina int, seccion text,
                                      texto text, embedding jsonb)
  on conflict (doc_id, ordinal) do nothing;
$$;

-- Búsqueda solo vectorial; se conserva para instalaciones que aún no se actualizan.
create or replace function public.folio_buscar(consulta extensions.vector, documentos text[], cantidad int)
returns table(doc_id text, nombre text, pagina int, ordinal int, texto text, similitud double precision)
language sql stable set search_path = '' as $$
  select f.doc_id, f.nombre, f.pagina, f.ordinal, f.texto,
         1 - (f.embedding operator(extensions.<=>) consulta) as similitud
  from public.folio_fragmentos f
  where f.doc_id = any(documentos)
  order by f.embedding operator(extensions.<=>) consulta, f.doc_id, f.ordinal
  limit least(greatest(cantidad, 1), 8);
$$;

-- Búsqueda híbrida: une la distancia coseno exacta y el texto completo en español con Reciprocal Rank Fusion.
-- La consulta léxica usa OR entre términos para que una pregunta natural no exija todas sus palabras.
create or replace function public.folio_buscar_hibrida(consulta_texto text, consulta extensions.vector,
                                                      documentos text[], cantidad int)
returns table(doc_id text, nombre text, pagina int, ordinal int, seccion text, texto text,
              similitud double precision, rango_vector int, rango_texto int, puntaje double precision)
language sql stable set search_path = '' as $$
  with semantica as (
    select f.doc_id, f.ordinal,
           (row_number() over (order by f.embedding operator(extensions.<=>) consulta, f.doc_id, f.ordinal))::int
             as rango
    from public.folio_fragmentos f
    where f.doc_id = any(documentos)
    order by rango
    limit 50
  ),
  terminos as (
    select string_agg(quote_literal(l), ' | ')::tsquery as q
    from unnest(tsvector_to_array(to_tsvector('spanish'::regconfig, consulta_texto))) as l
  ),
  lexica as (
    select f.doc_id, f.ordinal,
           (row_number() over (order by ts_rank_cd(f.fts, t.q) desc, f.doc_id, f.ordinal))::int as rango
    from public.folio_fragmentos f, terminos t
    where t.q is not null and f.doc_id = any(documentos) and f.fts @@ t.q
    order by rango
    limit 50
  ),
  fusion as (
    select coalesce(s.doc_id, l.doc_id) as doc_id, coalesce(s.ordinal, l.ordinal) as ordinal,
           s.rango as rango_vector, l.rango as rango_texto,
           coalesce(1.0 / (60 + s.rango), 0) + coalesce(1.0 / (60 + l.rango), 0) as puntaje
    from semantica s full outer join lexica l on s.doc_id = l.doc_id and s.ordinal = l.ordinal
  )
  select f.doc_id, f.nombre, f.pagina, f.ordinal, f.seccion, f.texto,
         1 - (f.embedding operator(extensions.<=>) consulta) as similitud,
         u.rango_vector, u.rango_texto, u.puntaje::double precision
  from fusion u
  join public.folio_fragmentos f on f.doc_id = u.doc_id and f.ordinal = u.ordinal
  order by u.puntaje desc, f.doc_id, f.ordinal
  limit least(greatest(cantidad, 1), 30);
$$;

create or replace function public.folio_borrar(documento text)
returns integer language sql set search_path = '' as $$
  with borrados as (delete from public.folio_fragmentos where doc_id = documento returning 1)
  select count(*)::int from borrados;
$$;

-- Retención: borra lo indexado hace más de N días. Ejemplo con pg_cron, todos los días a las 3:00:
--   select cron.schedule('folio-purgar', '0 3 * * *', $$select public.folio_purgar(30)$$);
create or replace function public.folio_purgar(dias integer)
returns integer language sql set search_path = '' as $$
  with borrados as (delete from public.folio_fragmentos
                    where creado < now() - make_interval(days => dias) returning 1)
  select count(*)::int from borrados;
$$;

revoke all on function public.folio_existe(text), public.folio_guardar(jsonb),
  public.folio_buscar(extensions.vector, text[], int),
  public.folio_buscar_hibrida(text, extensions.vector, text[], int),
  public.folio_borrar(text), public.folio_purgar(integer) from public, anon, authenticated;
grant execute on function public.folio_existe(text), public.folio_guardar(jsonb),
  public.folio_buscar(extensions.vector, text[], int),
  public.folio_buscar_hibrida(text, extensions.vector, text[], int),
  public.folio_borrar(text), public.folio_purgar(integer) to service_role;
