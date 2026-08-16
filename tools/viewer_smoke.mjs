/* Drive the viewer in a real DOM and fail on the first thing it throws.
 *
 * `node --check` proves the file parses. It proves nothing at all about a
 * click, and viewer.js is the largest single file in the repo: five views, a
 * details panel, an SVG canvas you can drag, and a payload that can be
 * replaced underneath all of it while a build runs. This actually uses it.
 *
 *     PYTHONPATH=src python tools/viewer_payloads.py build/viewer-fixtures
 *     node tools/viewer_smoke.mjs build/viewer-fixtures
 *
 * Needs jsdom, which lives in frontend/ with the rest of the dev tooling:
 *
 *     cd frontend && npm install
 *
 * Four runs, because the failures are in the combinations: the full payload in
 * both languages, a growing forest that then finishes (what a live build
 * does), and a payload with none of the optional things, which must behave
 * exactly as it always did.
 */
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = join(HERE, '..')
// jsdom is a dev dependency of the frontend package, not of this script.
const require = createRequire(join(ROOT, 'frontend', 'package.json'))
const { JSDOM } = require('jsdom')

const fixtures = resolve(process.argv[2] || join(ROOT, 'build', 'viewer-fixtures'))
const read = (name) => JSON.parse(readFileSync(join(fixtures, name), 'utf8'))

const viewer = readFileSync(
  join(ROOT, 'src', 'calltrees', 'render', 'assets', 'viewer.js'),
  'utf8',
)
const full = read('payload-full.json')
const partial = read('payload-partial.json')
const bare = read('payload-bare.json')

const problems = []

function run(label, lang, first, then) {
  const dom = new JSDOM(
    '<!doctype html><html><body><div id="app"></div></body></html>',
    { runScripts: 'outside-only', pretendToBeVisual: true },
  )
  const { window } = dom
  window.addEventListener('error', (e) =>
    problems.push(`${label}: window error: ${e.message}`),
  )
  window.console.error = (...args) =>
    problems.push(`${label}: console.error: ${args.join(' ')}`)

  const fail = (what, err) =>
    problems.push(
      `${label}: ${what}: ${
        err && err.stack ? err.stack.split('\n').slice(0, 3).join(' | ') : err
      }`,
    )

  try {
    window.eval(viewer)
  } catch (err) {
    return fail('loading viewer.js', err)
  }

  const root = window.document.getElementById('app')
  try {
    window.renderViewer(first, root, lang)
  } catch (err) {
    return fail('renderViewer', err)
  }

  const $ = (s) => root.querySelector(s)
  const $$ = (s) => Array.from(root.querySelectorAll(s))
  const click = (el, what) => {
    if (!el) return problems.push(`${label}: nothing to click for ${what}`)
    try {
      el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
    } catch (err) {
      fail(`click ${what}`, err)
    }
  }

  // -- the shell ------------------------------------------------------------
  for (const sel of ['.bar', '.panel', '.insp', '.insp-b', '.lineage', '.stats']) {
    if (!$(sel)) problems.push(`${label}: missing ${sel}`)
  }

  // -- every view renders ---------------------------------------------------
  // Analysis included on EVERY payload, scored or not.
  for (const view of ['graph', 'cards', 'tree', 'timeline', 'table', 'analysis']) {
    const tab = $(`.tabs button[data-view="${view}"]`)
    if (!tab) {
      problems.push(`${label}: no ${view} tab`)
      continue
    }
    if (tab.hidden) problems.push(`${label}: the ${view} tab is hidden`)
    click(tab, `tab ${view}`)
    if (!$('.panel').innerHTML.trim()) problems.push(`${label}: ${view} rendered nothing`)
  }

  // -- the analysis tab actually analyses ------------------------------------
  click($('.tabs button[data-view="analysis"]'), 'tab analysis')
  if ($$('.an .card').length < 3) {
    problems.push(`${label}: analysis drew ${$$('.an .card').length} cards`)
  }
  if (!$('.an .hrow')) problems.push(`${label}: no bars in the busiest-numbers chart`)
  if (!$('.an .colbar')) problems.push(`${label}: no columns in the time chart`)
  if (!$('.atable tbody tr')) problems.push(`${label}: no ranked trees table`)
  if (!$('.mx .mx-c')) problems.push(`${label}: no contact matrix`)
  const logicRows = (showing) => Object.keys((showing.scores || {}).logics || {})
  if (logicRows(first).length && !$('.an .hrow')) {
    problems.push(`${label}: logics in the payload but no rollup in analysis`)
  }
  // A sequential scale with no key leaves the reader guessing what dark means.
  if (!$('.mxkey .mxramp')) problems.push(`${label}: the matrix has no scale key`)
  // A number on every mark is the anti-pattern: the extreme is labelled and the
  // rest live in the hover. (Ties at the top may label more than one column,
  // which is fine — labelling ALL of them is not.)
  for (const plot of $$('.an .cols')) {
    const labelled = plot.querySelectorAll('.colcap').length
    const columns = plot.querySelectorAll('.colslot').length
    if (columns > 2 && labelled >= columns) {
      problems.push(`${label}: a column chart labelled every one of ${columns} columns`)
    }
  }
  // Two series means a legend, always.
  if (!$('.an .keys .key')) problems.push(`${label}: the two-series chart has no legend`)

  // -- zoom ------------------------------------------------------------------
  click($('.tabs button[data-view="graph"]'), 'tab graph')
  const level = () => $('.x-zoom .zlevel').textContent
  const drawnWidth = () => parseFloat($('.gwrap')?.style.width || '0')
  const wasLevel = level()
  const wasWidth = drawnWidth()
  click($('.x-zin'), 'zoom in')
  if (level() === wasLevel) problems.push(`${label}: zooming in did not change the level`)
  if (!(drawnWidth() > wasWidth)) problems.push(`${label}: zooming in did not resize the canvas`)
  click($('.x-zout'), 'zoom out')
  click($('.x-zout'), 'zoom out')
  if (!(drawnWidth() < wasWidth)) problems.push(`${label}: zooming out did not resize the canvas`)
  if ($('.x-zoom').hidden) problems.push(`${label}: the zoom control is hidden in the graph`)
  click($('.tabs button[data-view="table"]'), 'tab table')
  if (!$('.x-zoom').hidden) problems.push(`${label}: the zoom control shows outside the graph`)
  click($('.tabs button[data-view="graph"]'), 'tab graph')

  // -- a selection of each kind fills the panel ------------------------------
  click($('.tabs button[data-view="tree"]'), 'tab tree')
  click($('.tree .node'), 'a call row')
  if ($('.insp-b').textContent.trim().length < 10) {
    problems.push(`${label}: the panel is empty after selecting a call`)
  }

  // -- the transcript lives in the call's details, as a conversation ---------
  // Which call has which transcript is a property of the fixture, so the two
  // cases are looked up rather than assumed: one with several speakers (the
  // normal case) and one with a single undivided turn (a service that cannot
  // diarise, which must still read as a conversation of one).
  if (first.transcripts) {
    const items = first.transcripts.items || {}
    const speakersIn = (id) =>
      new Set((items[id].segments || []).map((s) => s.speaker || '')).size
    const open = (wanted) => {
      for (const row of $$('.tree .node')) {
        click(row, 'a call row')
        if ($('.insp-b').dataset.subject === wanted) return true
      }
      return false
    }

    const chatty = Object.keys(items).find((id) => speakersIn(id) > 1)
    if (!chatty) problems.push(`${label}: the fixture has no multi-speaker transcript`)
    else if (!open(chatty)) {
      problems.push(`${label}: could not reach ${chatty} from the tree`)
    } else if (!$('.insp-b .chat .bub')) {
      problems.push(`${label}: ${chatty} shows no conversation in its details`)
    } else {
      const sides = new Set($$('.insp-b .chat .bub').map((b) => b.className))
      if (sides.size < 2) problems.push(`${label}: every turn landed on the same side`)
      // The engine's label, kept rather than replaced by a party's name.
      if (!$('.insp-b .chat .who')) {
        problems.push(`${label}: no speaker label on the conversation`)
      }
    }

    const undivided = Object.keys(items).find(
      (id) => (items[id].segments || []).length === 1,
    )
    if (undivided && open(undivided)) {
      const bubbles = $$('.insp-b .chat .bub').length
      if (bubbles !== 1) {
        problems.push(`${label}: an undivided transcript drew ${bubbles} turns, not 1`)
      }
    }
  }
  click($('.tcap .cap-text'), 'a tree caption')
  if (!$('.insp .what').textContent) {
    problems.push(`${label}: the panel names no kind after selecting a tree`)
  }
  const contributor = $('.insp-b .contrib')
  if (contributor) click(contributor, 'a score contributor')

  // -- the logics applied to a call, in that call's own details -------------
  const applied = ((first.scores || {}).logics) || {}
  const withLogics = Object.keys(applied)
  if (withLogics.length) {
    // A call whose rules include one that fired WITHOUT a score: the flag has
    // to read as a flag, never as a bar sitting at zero.
    const flagged = withLogics.find((id) =>
      applied[id].some((l) => l.score === null || l.score === undefined),
    )
    const target = flagged || withLogics[0]
    let opened = false
    click($('.tabs button[data-view="tree"]'), 'tab tree')
    for (const row of $$('.tree .node')) {
      click(row, 'a call row')
      if ($('.insp-b').dataset.subject === target) {
        opened = true
        break
      }
    }
    if (!opened) problems.push(`${label}: could not open ${target} to see its logics`)
    else {
      if (!$('.insp-b .logic')) {
        problems.push(`${label}: ${target} shows no logics in its details`)
      }
      if (!$('.insp-b .lgbar span')) {
        problems.push(`${label}: no logic drew a score bar`)
      }
      if (flagged && !$('.insp-b .lgflag')) {
        problems.push(`${label}: a logic with no score drew no 'fired' flag`)
      }
      if (flagged && $$('.insp-b .lgbar').length >= applied[target].length) {
        problems.push(`${label}: a scoreless logic was drawn as a bar`)
      }
    }
  }

  // -- folding, focusing, depth ---------------------------------------------
  click($('.tcap .fold'), 'fold a tree')
  if (!$('.tsec.folded')) problems.push(`${label}: folding did nothing`)
  click($('.tcap .fold'), 'unfold a tree')
  click($('.tcap .x-focus'), 'focus a tree')
  if ($('.focused').hidden) problems.push(`${label}: the focus chip stayed hidden`)
  if ($$('.tsec').length !== 1) {
    problems.push(`${label}: focus showed ${$$('.tsec').length} trees, not 1`)
  }
  click($('.focused .x-unfocus'), 'clear focus')
  if ($$('.tsec').length < 2) problems.push(`${label}: clearing focus did not restore`)

  const depth = $('.x-depth')
  if (!depth) problems.push(`${label}: no depth control`)
  else {
    depth.value = '0'
    depth.dispatchEvent(new window.Event('change', { bubbles: true }))
    if ($('.tree li ul') && !$('.tree li.collapsed')) {
      problems.push(`${label}: depth 0 collapsed nothing`)
    }
  }
  click($('.x-collapse'), 'collapse all')
  click($('.x-expand'), 'expand all')

  // -- the filter reaches further than what is printed -----------------------
  const q = $('.q')
  const type = (text) => {
    q.value = text
    q.dispatchEvent(new window.Event('input', { bubbles: true }))
  }
  click($('.tabs button[data-view="tree"]'), 'tab tree')
  type('alice')
  if (!$$('.hit').length) problems.push(`${label}: filter "alice" matched nothing`)
  if (first.transcripts) {
    type('barrier') // a word that exists only in a transcript
    if (!$$('.hit').length) problems.push(`${label}: the filter misses transcript text`)
  }
  type('')

  // -- the panel can be put away and brought back ----------------------------
  click($('.x-details'), 'hide the panel')
  if (!$('.insp').classList.contains('hidden')) {
    problems.push(`${label}: the details toggle did not hide the panel`)
  }
  click($('.x-details'), 'show the panel')

  // -- a payload replaced underneath it, which is what a live build does -----
  if (then) {
    click($('.tabs button[data-view="tree"]'), 'tab tree')
    click($('.tree .node'), 'a call row')
    const selected = $('.insp-b').dataset.subject
    if (!selected) problems.push(`${label}: the panel names no subject`)
    const before = $('.tabs button[aria-selected="true"]').dataset.view

    try {
      window.updateViewer(then)
    } catch (err) {
      fail('updateViewer', err)
    }

    if ($('.tabs button[aria-selected="true"]').dataset.view !== before) {
      problems.push(`${label}: the update changed the tab`)
    }
    if (!$('.panel').innerHTML.trim()) problems.push(`${label}: the update rendered nothing`)

    // The one that matters. A selection is remembered by id, never by
    // position, so a landing layer must not move the reader onto another call
    // -- and the panel must still be ABOUT that call, not merely labelled
    // with it.
    if (selected && JSON.stringify(then).includes(`"${selected}"`)) {
      const now = $('.insp-b').dataset.subject
      if (now !== selected) {
        problems.push(`${label}: the selection moved from ${selected} to ${now}`)
      } else if (!$('.insp-b').textContent.includes(selected)) {
        problems.push(`${label}: the panel says ${selected} but shows another call`)
      }
    }
  }

  // -- the graph, with a face in it where a directory supplied one -----------
  const showing = then || first
  click($('.tabs button[data-view="graph"]'), 'tab graph')
  const svg = $('svg.graph')
  if (!svg) problems.push(`${label}: no graph svg`)
  else if (showing.identities && !svg.querySelector('image')) {
    problems.push(`${label}: no identity photo drawn in the graph`)
  }

  // -- and the same graph at ticket size ------------------------------------
  const chipWidth = parseFloat($('.graph .gbox')?.getAttribute('width') || '0')
  click($('.tabs button[data-view="cards"]'), 'tab cards')
  const ticket = $('.graph .gticket')
  if (!ticket) problems.push(`${label}: the cards view drew no tickets`)
  else {
    const ticketWidth = parseFloat(ticket.getAttribute('width') || '0')
    if (!(ticketWidth > chipWidth)) {
      problems.push(
        `${label}: the ticket (${ticketWidth}) is not bigger than the chip (${chipWidth})`,
      )
    }
    if (showing.identities) {
      // The whole point of the size: a name and a role at a size you can read.
      if (!$('.graph .gname')) problems.push(`${label}: no name on the tickets`)
      if (!$('.graph .grole')) problems.push(`${label}: no role line on any ticket`)
      if (!$('.graph .gtag')) problems.push(`${label}: no tags on any ticket`)
      if (!$('.graph image')) problems.push(`${label}: no photo on any ticket`)
    }
    // A party with no card still gets a ticket -- with initials on the disc.
    if (!$('.graph .ginit') && !showing.identities) {
      problems.push(`${label}: a ticket with no card drew no initials either`)
    }
  }
  click($('.tabs button[data-view="graph"]'), 'tab graph')

  window.close()
}

run('en/full', 'en', full, partial)
run('he/full', 'he', full, partial)
run('en/partial->full', 'en', partial, full)
run('en/bare', 'en', bare, null)

if (problems.length) {
  console.log(`FAIL (${problems.length})`)
  problems.forEach((p) => console.log('  - ' + p))
  process.exit(1)
}
console.log('OK - the viewer drove clean in every mode')
