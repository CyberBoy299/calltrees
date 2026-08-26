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
 * Five runs, because the failures are in the combinations: the full payload in
 * both languages, a growing forest that then finishes (what a live build
 * does), a payload with none of the optional things, which must behave exactly
 * as it always did, and one whose transcripts carry no times, where the thing
 * to check is that nothing was drawn.
 */
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = join(HERE, '..')          // backend/
const REPO = join(ROOT, '..')          // the repository, holding frontend/
// jsdom is a dev dependency of the frontend package, not of this script -- the
// two deploy separately, and this is the one place the backend borrows from it.
const require = createRequire(join(REPO, 'frontend', 'package.json'))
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
const untimed = read('payload-untimed.json')

const problems = []

/* The calls of the first pair that speaks more than once inside one tree --
 * what the graph draws as a single arrow with a ×N badge, and what the details
 * panel has to take apart again. Read off the payload rather than hard-coded,
 * so the fixture can change without silently skipping the case. */
function mergedRun(payload) {
  for (const forest of payload.forests || []) {
    for (const tree of forest.trees || []) {
      const calls = []
      const walk = (n) => {
        calls.push(n)
        ;(n.children || []).forEach(walk)
      }
      ;(tree.roots || []).forEach(walk)
      const byPair = new Map()
      for (const c of calls) {
        const key = c.caller + '>' + c.receiver
        if (!byPair.has(key)) byPair.set(key, [])
        byPair.get(key).push(c)
      }
      for (const group of byPair.values()) {
        if (group.length > 1) return group.slice().sort((a, b) => a.start - b.start)
      }
    }
  }
  return null
}

/* The order the trees ought to appear in chronologically, read straight off
 * the payload: earliest call in each tree, forests kept in their own order.
 * Computed here rather than trusted from the viewer, so this checks the
 * ordering rather than agreeing with it. */
function chronological(payload) {
  const keys = []
  for (const [fi, forest] of (payload.forests || []).entries()) {
    const trees = (forest.trees || []).map((tree, ti) => {
      let t0 = Infinity
      const walk = (node) => {
        if (node.start < t0) t0 = node.start
        for (const child of node.children || []) walk(child)
      }
      for (const root of tree.roots || []) walk(root)
      const first = (tree.roots || [])[0]
      return {
        key: `${fi}:${first ? first.call_id : ti}`,
        t0: t0 === Infinity ? 0 : t0,
        index: ti + 1,
      }
    })
    trees.sort((a, b) => a.t0 - b.t0 || a.index - b.index)
    for (const tree of trees) keys.push(tree.key)
  }
  return keys
}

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

  // Open a call by id from the indented view, wherever it is.
  const openCall = (wanted) => {
    for (const row of $$('.tree .node')) {
      click(row, 'a call row')
      if ($('.insp-b').dataset.subject === wanted) return true
    }
    return false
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
    const open = openCall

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
      // An offset is drawn where the service measured one and NOWHERE else.
      // A turn stamped 0:00 because nobody timed it is a measurement the tool
      // invented, which is the whole reason a missing time stays missing.
      const timed = (items[chatty].segments || []).filter(
        (s) => s.start !== null && s.start !== undefined,
      ).length
      const stamps = $$('.insp-b .chat .at').length
      if (stamps !== timed) {
        problems.push(
          `${label}: ${chatty} drew ${stamps} offsets for ${timed} timed turns`,
        )
      }
      // A turn is stamped with the WALL CLOCK it was said at -- the call's own
      // start plus the offset the engine measured -- so it lines up with every
      // other time on the page. The offset itself is not lost; it moved into
      // the tooltip, which is where the measured quantity belongs.
      const stamp = $('.insp-b .chat .at')
      if (stamp) {
        if (!/^\d{2}:\d{2}:\d{2}$/.test(stamp.textContent.trim())) {
          problems.push(
            `${label}: a turn reads "${stamp.textContent.trim()}", not a wall clock`,
          )
        }
        if (!/\d+:\d\d/.test(stamp.getAttribute('title') || '')) {
          problems.push(`${label}: the turn's tooltip lost the measured offset`)
        }
      }
      // Where the config said the channels ARE the call's two sides, the turn
      // is named for the party (through the same card/identification/number
      // preference every view uses) and the engine's own label moves into the
      // tooltip. Where it did not, the label stays and claims nothing.
      const named = (items[chatty].segments || []).some((s) => s.party)
      const who = $('.insp-b .chat .who')
      if (named && who) {
        const hint = who.getAttribute('title') || ''
        if (!/\+?\d/.test(hint)) {
          problems.push(`${label}: a named party does not carry its number`)
        }
      }
      // One answer, two languages: a switch per language, the shown one
      // pressed, and picking the other changes the words without emptying it.
      const versions = (items[chatty].alternates || []).length + 1
      const buttons = $$('.insp-b .langs2 button')
      if (versions > 1) {
        if (buttons.length !== versions) {
          problems.push(
            `${label}: ${buttons.length} language buttons for ${versions} languages`,
          )
        }
        const before = $('.insp-b .chat').textContent
        const other = buttons.find((b) => b.getAttribute('aria-pressed') !== 'true')
        if (!other) problems.push(`${label}: no other language to switch to`)
        else {
          click(other, 'another transcript language')
          const after = $('.insp-b .chat').textContent
          if (!after.trim()) problems.push(`${label}: switching language emptied the panel`)
          if (after === before) problems.push(`${label}: switching language changed nothing`)
          // It is a page preference, so the next call opens in it too.
          const pressed = $('.insp-b .langs2 button[aria-pressed="true"]')
          if (!pressed || pressed.dataset.speechLang !== other.dataset.speechLang) {
            problems.push(`${label}: the language switch did not stay switched`)
          }
          click(buttons.find((b) => b.dataset.speechLang !== other.dataset.speechLang),
                'back to the first language')
        }
      } else if (buttons.length) {
        problems.push(`${label}: a language switch with only one language`)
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

  // -- a run of calls drawn as one arrow, taken apart in the panel -----------
  //
  // The failure this guards against is the quiet one: a run shown as a single
  // call, with one score and one transcript standing in for several.
  const merged = mergedRun(first)
  if (merged) {
    const ids = merged.map((c) => c.call_id)
    click($('.tabs button[data-view="tree"]'), 'tab tree')
    if (!openCall(ids[0])) {
      problems.push(`${label}: could not open ${ids[0]}, the first call of a run`)
    } else {
      const tabs = () => $$('.insp-b .ctab')
      if (tabs().length !== ids.length) {
        problems.push(
          `${label}: a run of ${ids.length} calls drew ${tabs().length} tabs`,
        )
      }
      if ($$('.insp-b .ctab.on').length !== 1) {
        problems.push(`${label}: ${$$('.insp-b .ctab.on').length} tabs are open at once`)
      }
      if ($('.insp-b .ctab.on')?.dataset.tabCall !== ids[0]) {
        problems.push(`${label}: the open tab is not the call that was selected`)
      }

      // Every call of the run is reachable, and reaching one moves the whole
      // panel -- its times, its score and its words -- onto that call.
      const last = ids[ids.length - 1]
      click($(`.insp-b .ctab[data-tab-call="${last}"]`), `tab for ${last}`)
      if ($('.insp-b').dataset.subject !== last) {
        problems.push(`${label}: a tab did not move the panel onto ${last}`)
      }
      if ($('.insp-b .ctab.on')?.dataset.tabCall !== last) {
        problems.push(`${label}: the tab strip did not follow the panel`)
      }
      const speech = (first.transcripts || {}).items || {}
      if (speech[last]) {
        const bubbles = $$('.insp-b .chat .bub').length
        const turns = (speech[last].segments || []).length
        if (bubbles !== turns) {
          problems.push(
            `${label}: ${last} drew ${bubbles} turns, its transcript has ${turns}`,
          )
        }
      }
      // Pressing the tab that is already open must not close the panel.
      click($(`.insp-b .ctab[data-tab-call="${last}"]`), `tab for ${last} again`)
      if ($('.insp-b').dataset.subject !== last) {
        problems.push(`${label}: re-pressing the open tab lost the selection`)
      }

      // Each tab carries its own call's score, on the same scale as the rest
      // of the page -- and an unscored call in a scored run says so rather
      // than borrowing a number from its neighbours.
      if (first.scores) {
        const scores = (first.scores.calls || {})
        for (const id of ids) {
          const tab = $(`.insp-b .ctab[data-tab-call="${id}"]`)
          if (!tab) continue
          const value = scores[id]
          if (value === undefined || value === null) {
            if (tab.classList.contains('scored')) {
              problems.push(`${label}: unscored ${id} drew a score on its tab`)
            }
          } else {
            const wanted = String(Math.round(value * 10) / 10)
            if (tab.querySelector('.ctv')?.textContent !== wanted) {
              problems.push(
                `${label}: the tab for ${id} says ` +
                  `"${tab.querySelector('.ctv')?.textContent}", not ${wanted}`,
              )
            }
          }
        }

        // And the arrow those calls were merged into reports the HIGHEST of
        // them -- an average would hide one loud call inside a quiet run.
        const rated = ids
          .map((id) => scores[id])
          .filter((v) => v !== undefined && v !== null)
        if (rated.length) {
          const top = String(Math.round(Math.max(...rated) * 10) / 10)
          click($('.tabs button[data-view="graph"]'), 'tab graph')
          // THIS run's arrow, not merely the first bundled one on the page: a
          // forest can hold several runs, and the graph stacks its trees in
          // score order, so position says nothing about which is which.
          const edge = $$('.graph .gedge.multi').find((el) =>
            (el.dataset.text || '').includes(ids[0]),
          )
          if (!edge) problems.push(`${label}: the merged run drew no bundled edge`)
          else {
            edge.dispatchEvent(
              new window.MouseEvent('mousemove', { bubbles: true }),
            )
            const tipText = window.document.querySelector('.viz-tip')?.textContent || ''
            if (!tipText.includes(top)) {
              problems.push(
                `${label}: the arrow's tooltip does not report the highest score (${top})`,
              )
            }
          }
          click($('.tabs button[data-view="tree"]'), 'tab tree')
        }
      }
    }
  }

  // -- a call selection lights one episode, not one number everywhere --------
  //
  // A busy number holds a card in nearly every tree on screen. Lighting all of
  // them because one call was clicked answers "who was on this call" in ten
  // places at once, and nine of them are other episodes.
  click($('.tabs button[data-view="graph"]'), 'tab graph')
  const cardTrees = new Map()
  for (const node of $$('.graph .gnode')) {
    if (!cardTrees.has(node.dataset.node)) cardTrees.set(node.dataset.node, new Set())
    cardTrees.get(node.dataset.node).add(node.dataset.tree)
  }
  const busy = [...cardTrees].find(([, trees]) => trees.size > 1)
  if (!busy) {
    problems.push(`${label}: no number has a card in two trees, so nothing is proven`)
  } else {
    const [number] = busy
    const edge = $$('.graph .gedge').find((e) => (e.dataset.text || '').includes(number))
    if (!edge) problems.push(`${label}: no edge touches ${number}`)
    else {
      click(edge, `an edge on ${number}`)
      const lit = $$('.graph .gnode.sel, .graph .gnode.anc')
      if (!lit.length) problems.push(`${label}: clicking a call lit no cards at all`)
      const trees = new Set(lit.map((n) => n.dataset.tree))
      if (trees.size > 1) {
        problems.push(
          `${label}: a call selection lit cards in ${trees.size} trees, not 1`,
        )
      }
      if (edge.dataset.tree && !trees.has(edge.dataset.tree)) {
        problems.push(`${label}: the lit cards are not in the clicked call's tree`)
      }
      // The two parties of the call, and nothing else standing in for them.
      if (lit.length > 2) {
        problems.push(`${label}: a call selection lit ${lit.length} cards, not 2`)
      }
      // Its edges are confined the same way -- an edge lit in a tree whose
      // cards are dark would be the same claim made twice over.
      const litEdges = $$('.graph .gedge.sel, .graph .gedge.anc')
      for (const el of litEdges) {
        if (el.dataset.tree && !trees.has(el.dataset.tree)) {
          problems.push(`${label}: an edge outside the clicked call's tree stayed lit`)
          break
        }
      }
      click($('.lineage .x-clear'), 'clear the selection')
    }
  }
  click($('.tabs button[data-view="tree"]'), 'tab tree')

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

  // -- ordering: the reading order moves, the numbering does not ------------
  const sorter = $('.x-sort')
  const sortWrap = $('.x-sortwrap')
  if (!sorter || !sortWrap) {
    problems.push(`${label}: no order control`)
  } else if (!first.scores) {
    // Nothing to order by, so it must not be offering to.
    if (!sortWrap.hidden) {
      problems.push(`${label}: the order control showed on a payload with no scores`)
    }
  } else {
    if (sortWrap.hidden) {
      problems.push(`${label}: the order control hid itself on a scored payload`)
    }
    const captions = () =>
      new Map(
        $$('.tsec').map((section) => [
          section.dataset.tree,
          section.querySelector('.tcap').textContent.trim(),
        ]),
      )
    const named = captions()
    sorter.value = 'time'
    sorter.dispatchEvent(new window.Event('change', { bubbles: true }))
    const reordered = captions()
    const shown = [...reordered.keys()].join('|')
    const wanted = chronological(first).join('|')
    if (shown !== wanted) {
      problems.push(
        `${label}: chronological order was ${shown}, expected ${wanted}`,
      )
    }
    for (const [key, caption] of named) {
      if (reordered.get(key) !== caption) {
        problems.push(`${label}: sorting renumbered tree ${key}`)
      }
    }
    sorter.value = 'score'
    sorter.dispatchEvent(new window.Event('change', { bubbles: true }))
    if ([...captions().keys()].join('|') !== [...named.keys()].join('|')) {
      problems.push(`${label}: switching back did not restore the score order`)
    }
  }

  // -- the grade filter: a post-run narrowing, in trees and in calls -------
  const gmin = $('.x-gmin')
  const gbar = $('.gradebar')
  if (!gmin || !gbar) {
    problems.push(`${label}: no grade filter`)
  } else if (!first.scores) {
    if (!gbar.hidden) {
      problems.push(`${label}: the grade filter showed with nothing to grade`)
    }
  } else {
    if (gbar.hidden) problems.push(`${label}: the grade filter hid itself on a scored payload`)
    click($('.tabs button[data-view="tree"]'), 'tab tree')
    const treesShown = () => $$('.tsec').length
    const before = treesShown()
    const type = (el, value) => {
      el.value = value
      el.dispatchEvent(new window.Event('input', { bubbles: true }))
    }
    // UNSCORED IS NOT BELOW A MINIMUM. A threshold above the top of the scale
    // keeps exactly the trees nobody judged -- reading "we did not say" as
    // "we said low" is the one mistake this filter must not make -- and the
    // count has to say what is left, because a filter that hid everything
    // looks exactly like a build that found nothing.
    const unjudged = (first.scores.trees || []).filter(
      (t) => t.score === null || t.score === undefined,
    ).length
    type(gmin, '1000')
    if (treesShown() !== unjudged) {
      problems.push(
        `${label}: an impossible minimum left ${treesShown()} tree(s), ` +
          `expected the ${unjudged} nobody judged`,
      )
    }
    if (!$('.gcount').textContent.trim()) {
      problems.push(`${label}: the grade filter narrowed the forest and said nothing`)
    }
    // ...and the switch for whoever does want only what was judged.
    if (unjudged) {
      $('.x-gunscored').checked = true
      $('.x-gunscored').dispatchEvent(new window.Event('change', { bubbles: true }))
      if (treesShown() !== 0) {
        problems.push(
          `${label}: hiding unscored still left ${treesShown()} tree(s) above an ` +
            'impossible minimum',
        )
      }
      $('.x-gunscored').checked = false
      $('.x-gunscored').dispatchEvent(new window.Event('change', { bubbles: true }))
    }
    type(gmin, '')
    if (treesShown() !== before) {
      problems.push(`${label}: clearing the grade filter did not restore the forest`)
    }
    // In calls mode a filtered call is hidden where it is a row and faded
    // where it is a link: a chain cannot lose a link without lying about it.
    const mode = $('.x-gmode')
    mode.value = 'calls'
    mode.dispatchEvent(new window.Event('change', { bubbles: true }))
    type(gmin, '1000')
    if (!$('.tree .gout')) {
      problems.push(`${label}: no call was marked out of grade in the tree view`)
    }
    if (treesShown() !== before) {
      problems.push(`${label}: filtering CALLS removed a tree`)
    }
    click($('.tabs button[data-view="table"]'), 'tab table')
    const scored = Object.keys(first.scores.calls || {}).length
    const rows = $$('table tbody tr').length
    if (rows >= scored + 1 && scored > 0) {
      // Every scored call should be gone; only the unjudged ones remain.
      problems.push(
        `${label}: the table kept ${rows} rows with every scored call filtered out`,
      )
    }
    type(gmin, '')
    mode.value = 'trees'
    mode.dispatchEvent(new window.Event('change', { bubbles: true }))
    click($('.tabs button[data-view="tree"]'), 'tab tree')
  }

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
// Transcripts a service gave no times for: every turn must draw its words and
// none of them an offset.
run('en/untimed', 'en', untimed, null)

if (problems.length) {
  console.log(`FAIL (${problems.length})`)
  problems.forEach((p) => console.log('  - ' + p))
  process.exit(1)
}
console.log('OK - the viewer drove clean in every mode')
