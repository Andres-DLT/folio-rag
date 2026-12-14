// Prueba supabase.sql contra Postgres con pgvector (PGlite). Cubre la actualización desde la versión 1,
// la idempotencia, la búsqueda híbrida con RRF, el borrado, la retención, los permisos y search_path.
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'
import assert from 'node:assert/strict'
import { PGlite } from '@electric-sql/pglite'
import { vector } from '@electric-sql/pglite-pgvector'

const aqui = dirname(fileURLToPath(import.meta.url))
const esquemaV1 = readFileSync(join(aqui, 'esquema_v1.sql'), 'utf8')
const esquema = readFileSync(join(aqui, '..', '..', 'supabase.sql'), 'utf8')
const DIM = 1536
const eje = (i, peso = 1) => { const v = new Array(DIM).fill(0); v[i] = peso; return v }
const suma = (...vs) => vs.reduce((a, b) => a.map((x, i) => x + b[i]))
const literal = (v) => `'[${v.join(',')}]'::extensions.vector`
let pruebas = 0
const probar = async (nombre, fn) => { await fn(); pruebas++; console.log('ok -', nombre) }

const db = new PGlite({ extensions: { vector } })
await db.exec(`create schema if not exists extensions;
  create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls;
  grant usage on schema public, extensions to anon, authenticated, service_role;`)

await probar('instala la versión 1 y guarda fragmentos sin sección', async () => {
  await db.exec(esquemaV1)
  const filas = [{ doc_id: 'viejo', ordinal: 0, nombre: 'viejo.pdf', pagina: 1,
    texto: 'La cuota mensual es de 80 pesos.', embedding: eje(0) }]
  await db.query('select public.folio_guardar($1::jsonb)', [JSON.stringify(filas)])
})

await probar('actualiza a la versión actual y es idempotente', async () => {
  await db.exec(esquema)
  await db.exec(esquema)
  const { rows } = await db.query(`select fts::text as fts, creado is not null as creado from public.folio_fragmentos where doc_id = 'viejo'`)
  assert.match(rows[0].fts, /cuot/)
  assert.equal(rows[0].creado, true)
})

await probar('guarda fragmentos con sección', async () => {
  const filas = [
    { doc_id: 'regl', ordinal: 0, nombre: 'reglamento.pdf', pagina: 1, seccion: 'Membresía y cuotas',
      texto: 'La cuota de inscripción es de 150 pesos y la cuota mensual es de 80 pesos.', embedding: eje(1) },
    { doc_id: 'regl', ordinal: 1, nombre: 'reglamento.pdf', pagina: 3, seccion: 'Préstamo de maquinaria',
      texto: 'La motocultora se presta como máximo 48 horas.', embedding: eje(2) },
    { doc_id: 'regl', ordinal: 2, nombre: 'reglamento.pdf', pagina: 4, seccion: 'Asambleas',
      texto: 'La asamblea se celebra el último sábado de cada mes.', embedding: eje(3) },
    { doc_id: 'otro', ordinal: 0, nombre: 'otro.pdf', pagina: 1, seccion: null,
      texto: 'Las cuotas de la liga de futbol se pagan en efectivo.', embedding: eje(4) },
  ]
  await db.query('select public.folio_guardar($1::jsonb)', [JSON.stringify(filas)])
  await db.query('select public.folio_guardar($1::jsonb)', [JSON.stringify(filas)])  // on conflict do nothing
  const { rows } = await db.query(`select count(*)::int as n, count(seccion)::int as con_seccion from public.folio_fragmentos where doc_id = 'regl'`)
  assert.deepEqual(rows[0], { n: 3, con_seccion: 3 })
  const existe = await db.query(`select public.folio_existe('regl') as si, public.folio_existe('nada') as no`)
  assert.deepEqual(existe.rows[0], { si: true, no: false })
})

await probar('la búsqueda léxica usa OR: una pregunta natural no exige todas sus palabras', async () => {
  // El vector apunta a la asamblea; el texto menciona la cuota. Ambos deben aparecer.
  const { rows } = await db.query(`select pagina, rango_vector, rango_texto from public.folio_buscar_hibrida(
    '¿Cuánto cuesta la cuota mensual?', ${literal(eje(3))}, array['regl'], 3)`)
  const cuota = rows.find((r) => r.pagina === 1)
  assert.ok(cuota, 'la página de la cuota debe aparecer')
  assert.equal(cuota.rango_texto, 1)
  assert.equal(rows.find((r) => r.pagina === 4).rango_vector, 1)
})

await probar('RRF pone primero lo que coincide en ambas listas', async () => {
  const { rows } = await db.query(`select pagina, rango_vector, rango_texto, puntaje from public.folio_buscar_hibrida(
    'motocultora préstamo', ${literal(suma(eje(2), eje(3, 0.9)))}, array['regl'], 3)`)
  assert.equal(rows[0].pagina, 3)
  assert.equal(rows[0].rango_vector, 1)
  assert.equal(rows[0].rango_texto, 1)
  assert.ok(rows[0].puntaje > rows[1].puntaje)
})

await probar('filtra por documentos y respeta la cantidad', async () => {
  const solo = await db.query(`select distinct doc_id from public.folio_buscar_hibrida('cuota', ${literal(eje(4))}, array['regl'], 30)`)
  assert.deepEqual(solo.rows.map((r) => r.doc_id), ['regl'])
  const dos = await db.query(`select * from public.folio_buscar_hibrida('cuota', ${literal(eje(1))}, array['regl','otro'], 2)`)
  assert.equal(dos.rows.length, 2)
  const vacia = await db.query(`select * from public.folio_buscar_hibrida('', ${literal(eje(1))}, array['regl'], 2)`)
  assert.equal(vacia.rows.length, 2, 'sin términos léxicos usa solo la parte vectorial')
})

await probar('la búsqueda vectorial anterior sigue funcionando', async () => {
  const { rows } = await db.query(`select pagina from public.folio_buscar(${literal(eje(2))}, array['regl'], 1)`)
  assert.deepEqual(rows, [{ pagina: 3 }])
})

await probar('borra un documento y purga lo antiguo', async () => {
  const borrados = await db.query(`select public.folio_borrar('otro') as n`)
  assert.equal(borrados.rows[0].n, 1)
  await db.exec(`update public.folio_fragmentos set creado = now() - interval '40 days' where doc_id = 'viejo'`)
  const purgados = await db.query(`select public.folio_purgar(30) as n`)
  assert.equal(purgados.rows[0].n, 1)
  const quedan = await db.query(`select count(*)::int as n from public.folio_fragmentos`)
  assert.equal(quedan.rows[0].n, 3)
})

await probar('anon y authenticated no pueden llamar las funciones; service_role sí', async () => {
  for (const rol of ['anon', 'authenticated']) {
    await db.exec(`set role ${rol}`)
    await assert.rejects(db.query(`select public.folio_existe('regl')`), /permission denied/)
    await db.exec('reset role')
  }
  await db.exec('set role service_role')
  const { rows } = await db.query(`select public.folio_existe('regl') as si`)
  assert.equal(rows[0].si, true)
  await db.exec('reset role')
})

await probar('todas las funciones fijan search_path vacío', async () => {
  const { rows } = await db.query(`select proname, proconfig from pg_proc where proname like 'folio_%' order by proname`)
  assert.equal(rows.length, 6)
  for (const r of rows) assert.ok((r.proconfig || []).some((c) => c.startsWith('search_path=')), r.proname)
})

console.log(`\n${pruebas} pruebas de SQL aprobadas`)
