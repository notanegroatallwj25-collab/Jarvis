// Jarvis in Minecraft: a real player in your world (mineflayer).
// Jarvis (Python) talks to this program on http://127.0.0.1:8766 with JSON: {"action": "...", ...}.
// Players can also type in the game chat: "jarvis follow me", "jarvis stop", "jarvis mine iron 5" ...
const http = require('http')
const mineflayer = require('mineflayer')
const { pathfinder, Movements, goals } = require('mineflayer-pathfinder')
const pvp = require('mineflayer-pvp').plugin
const collectBlock = require('mineflayer-collectblock').plugin
const toolPlugin = require('mineflayer-tool').plugin

const PORT = Number(process.env.JARVIS_MC_PORT || 8766)
let bot = null
let task = 'idle'            // what he is doing now, in words
let guarding = null          // player name he protects, or null
let lastError = ''
const events = []            // recent things that happened, for Jarvis to read out

function note (text) {
  events.push({ t: Date.now(), text })
  while (events.length > 30) events.shift()
  console.log('[mc]', text)
}

const HOSTILE = new Set(['zombie', 'husk', 'drowned', 'skeleton', 'stray', 'creeper', 'spider', 'cave_spider',
  'enderman', 'witch', 'slime', 'magma_cube', 'phantom', 'pillager', 'vindicator', 'evoker', 'ravager',
  'blaze', 'ghast', 'zombified_piglin', 'piglin_brute', 'hoglin', 'zoglin', 'silverfish', 'guardian',
  'wither_skeleton', 'bogged', 'breeze', 'creaking', 'vex', 'endermite', 'shulker', 'warden'])

// spoken words -> block names (he can also take real block ids like "oak_log")
const BLOCK_WORDS = {
  wood: ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'mangrove_log', 'cherry_log', 'pale_oak_log'],
  log: ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'mangrove_log', 'cherry_log', 'pale_oak_log'],
  logs: ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'mangrove_log', 'cherry_log', 'pale_oak_log'],
  stone: ['stone', 'cobblestone'],
  cobblestone: ['stone', 'cobblestone'],
  iron: ['iron_ore', 'deepslate_iron_ore'],
  coal: ['coal_ore', 'deepslate_coal_ore'],
  gold: ['gold_ore', 'deepslate_gold_ore'],
  diamond: ['diamond_ore', 'deepslate_diamond_ore'],
  diamonds: ['diamond_ore', 'deepslate_diamond_ore'],
  copper: ['copper_ore', 'deepslate_copper_ore'],
  redstone: ['redstone_ore', 'deepslate_redstone_ore'],
  lapis: ['lapis_ore', 'deepslate_lapis_ore'],
  emerald: ['emerald_ore', 'deepslate_emerald_ore'],
  dirt: ['dirt', 'grass_block'],
  sand: ['sand'],
  gravel: ['gravel']
}

function need () {
  if (!bot || !bot.entity) throw new Error('I am not in a Minecraft world. Use join first.')
}

function findPlayer (name) {
  need()
  const others = Object.values(bot.players).filter(p => p.entity && p.username !== bot.username)
  if (name) {
    const p = others.find(p => p.username.toLowerCase() === String(name).toLowerCase())
    if (p) return p
  }
  if (!others.length) throw new Error('I cannot see any player near me. Come closer (within about 100 blocks).')
  others.sort((a, b) => bot.entity.position.distanceTo(a.entity.position) - bot.entity.position.distanceTo(b.entity.position))
  return others[0]
}

function resetMoves () {
  const m = new Movements(bot)
  m.allowSprinting = true
  m.canDig = true
  bot.pathfinder.setMovements(m)
}

function stopAll () {
  if (!bot) return
  guarding = null
  try { bot.pvp.stop() } catch (e) {}
  try { bot.pathfinder.stop() } catch (e) {}
  try { bot.pathfinder.setGoal(null) } catch (e) {}
  try { bot.collectBlock.cancelTask() } catch (e) {}
  task = 'idle'
}

function inventory () {
  const counts = {}
  for (const it of bot.inventory.items()) counts[it.name] = (counts[it.name] || 0) + it.count
  return counts
}

function nearbyMobs (range = 16) {
  return Object.values(bot.entities)
    .filter(e => e !== bot.entity && e.name && e.position.distanceTo(bot.entity.position) < range && e.type !== 'player' && e.type !== 'object' && e.type !== 'orb')
    .map(e => ({ name: e.name, distance: Math.round(e.position.distanceTo(bot.entity.position)), hostile: HOSTILE.has(e.name) }))
    .sort((a, b) => a.distance - b.distance)
    .slice(0, 10)
}

function status () {
  if (!bot || !bot.entity) return { connected: false, task, lastError, events: events.slice(-8).map(e => e.text) }
  const p = bot.entity.position
  return {
    connected: true,
    name: bot.username,
    version: bot.version,
    health: Math.round(bot.health),
    food: bot.food,
    position: { x: Math.round(p.x), y: Math.round(p.y), z: Math.round(p.z) },
    dimension: bot.game.dimension,
    time: bot.time.isDay ? 'day' : 'night',
    task,
    guarding,
    holding: bot.heldItem ? bot.heldItem.name : 'nothing',
    inventory: inventory(),
    players: Object.values(bot.players).filter(x => x.username !== bot.username).map(x => x.username),
    mobs: nearbyMobs(),
    events: events.slice(-8).map(e => e.text),
    events_full: events.slice(-10)
  }
}

async function equipBest (kind) {
  // kind: 'weapon' or 'armor'
  const items = bot.inventory.items()
  if (kind === 'weapon') {
    const order = ['netherite_sword', 'diamond_sword', 'iron_sword', 'stone_sword', 'golden_sword', 'wooden_sword',
      'netherite_axe', 'diamond_axe', 'iron_axe', 'stone_axe', 'wooden_axe']
    for (const n of order) {
      const it = items.find(i => i.name === n)
      if (it) { await bot.equip(it, 'hand'); return n }
    }
    return null
  }
  const slots = { helmet: 'head', chestplate: 'torso', leggings: 'legs', boots: 'feet' }
  for (const [part, dest] of Object.entries(slots)) {
    for (const mat of ['netherite', 'diamond', 'iron', 'chainmail', 'golden', 'leather']) {
      const it = items.find(i => i.name === `${mat}_${part}`)
      if (it) { try { await bot.equip(it, dest) } catch (e) {} break }
    }
  }
}

async function eatIfHungry () {
  if (!bot || !bot.entity || bot.food >= 15 || bot.pvp.target) return
  const foods = bot.registry.foodsByName || {}
  const food = bot.inventory.items().find(i => foods[i.name] && !['rotten_flesh', 'spider_eye', 'poisonous_potato', 'pufferfish'].includes(i.name)) ||
               bot.inventory.items().find(i => foods[i.name])
  if (!food) return
  try { await bot.equip(food, 'hand'); await bot.consume(); note(`ate ${food.name}`) } catch (e) {}
}

// ------------------------------------------------------------------ actions
const actions = {
  async join ({ host = '127.0.0.1', port = 25565, username = 'Jarvis', version }) {
    if (bot && bot.entity) return `Already in the world as ${bot.username}.`
    if (bot) { try { bot.quit() } catch (e) {} bot = null }
    lastError = ''
    return await new Promise((resolve, reject) => {
      const opts = { host, port: Number(port), username, auth: 'offline', hideErrors: true }
      if (version) opts.version = version
      const b = mineflayer.createBot(opts)
      let settled = false
      const fail = (msg) => { if (!settled) { settled = true; lastError = msg; reject(new Error(msg)) } }
      const timer = setTimeout(() => fail('The world did not answer in 25 seconds. Is it open to LAN, and on version 26.1 or older?'), 25000)
      b.loadPlugin(pathfinder); b.loadPlugin(pvp); b.loadPlugin(collectBlock); b.loadPlugin(toolPlugin)
      b.once('spawn', () => {
        clearTimeout(timer); bot = b; resetMoves(); settled = true
        note(`joined ${host}:${port} as ${b.username} (Minecraft ${b.version})`)
        b.chat('Jarvis online. Say "jarvis help" for commands.')
        resolve(`Joined the world as ${b.username} (Minecraft ${b.version}).`)
      })
      b.on('kicked', (reason) => {
        let r = reason
        try { r = typeof reason === 'string' ? reason : JSON.stringify(reason) } catch (e) {}
        note('kicked: ' + String(r).slice(0, 200)); fail('The world kicked me: ' + String(r).slice(0, 200))
      })
      b.on('error', (err) => {
        const codes = [err && err.code, ...((err && err.errors) || []).map(x => x.code)].join(' ')
        let msg = String(err && err.message || err) + ' ' + codes
        if (/ECONNREFUSED/.test(msg)) msg = `Nothing is listening on port ${port}. Open your world to LAN first (Esc > Open to LAN).`
        if (/unsupported|not supported|Unsupported protocol/i.test(msg)) msg = 'This Minecraft version is too new for me. Play on 26.1 when I join.'
        note('error: ' + msg); fail(msg)
      })
      b.on('end', (why) => { note('left the world' + (why ? ': ' + why : '')); if (bot === b) bot = null; task = 'idle'; guarding = null })
      b.on('death', () => { note('I died'); stopAll() })
      b.on('health', () => { if (b.health < 7) note(`low health: ${Math.round(b.health)}`) })
      b.on('chat', (who, msg) => onChat(who, msg))
      b.on('physicsTick', guardTick)
      setInterval(eatIfHungry, 4000)
    })
  },

  async leave () {
    if (!bot) return 'I am not in a world.'
    stopAll(); bot.quit('bye'); bot = null
    return 'Left the world.'
  },

  async status () { return status() },

  async stop () { need(); stopAll(); return 'Stopped.' },

  async follow ({ player, distance = 2 }) {
    const p = findPlayer(player); stopAll(); resetMoves()
    bot.pathfinder.setGoal(new goals.GoalFollow(p.entity, Number(distance)), true)
    task = `following ${p.username}`
    return `Following ${p.username}.`
  },

  async come ({ player }) {
    const p = findPlayer(player); stopAll(); resetMoves()
    task = `coming to ${p.username}`
    const pos = p.entity.position
    await bot.pathfinder.goto(new goals.GoalNear(pos.x, pos.y, pos.z, 2))
    task = 'idle'
    return `I am next to ${p.username}.`
  },

  async goto ({ x, y, z }) {
    need(); stopAll(); resetMoves()
    task = `walking to ${x} ${y} ${z}`
    if (y === undefined || y === null) await bot.pathfinder.goto(new goals.GoalXZ(Number(x), Number(z)))
    else await bot.pathfinder.goto(new goals.GoalNear(Number(x), Number(y), Number(z), 1))
    task = 'idle'
    return `Arrived at ${x} ${y ?? ''} ${z}.`
  },

  async collect ({ block, count = 8 }) {
    need(); stopAll(); resetMoves()
    const word = String(block || '').toLowerCase().trim().replace(/\s+/g, '_')
    const names = BLOCK_WORDS[word] || BLOCK_WORDS[word.replace(/s$/, '')] || [word]
    const ids = names.map(n => bot.registry.blocksByName[n]).filter(Boolean).map(b => b.id)
    if (!ids.length) throw new Error(`I do not know a block called "${block}".`)
    const want = Math.max(1, Math.min(64, Number(count) || 8))
    task = `collecting ${want} ${word}`
    let got = 0
    for (let i = 0; i < want; i++) {
      if (task === 'idle') break                       // stopped
      const found = bot.findBlock({ matching: ids, maxDistance: 64 })
      if (!found) { note(`no more ${word} within 64 blocks`); break }
      try { await bot.collectBlock.collect(found); got++ } catch (e) { note(`could not collect ${word}: ${e.message}`); break }
    }
    task = 'idle'
    if (!got) throw new Error(`I could not find any ${word} within 64 blocks.`)
    return `Collected ${got} ${word}. Inventory: ${JSON.stringify(inventory())}`
  },

  async attack ({ mob }) {
    need()
    const want = mob ? String(mob).toLowerCase().replace(/\s+/g, '_').replace(/s$/, '') : null
    const target = bot.nearestEntity(e => e !== bot.entity && e.position.distanceTo(bot.entity.position) < 24 &&
      (want ? (e.name === want || (e.username || '').toLowerCase() === want) : HOSTILE.has(e.name)))
    if (!target) throw new Error(want ? `I cannot see a ${want} nearby.` : 'There are no hostile mobs near me.')
    await equipBest('weapon')
    bot.pvp.attack(target)
    task = `fighting a ${target.name || target.username}`
    return `Attacking the ${target.name || target.username}.`
  },

  async guard ({ player }) {
    const p = findPlayer(player); stopAll(); resetMoves()
    await equipBest('weapon'); await equipBest('armor')
    guarding = p.username
    bot.pathfinder.setGoal(new goals.GoalFollow(p.entity, 3), true)
    task = `guarding ${p.username}`
    return `Guarding ${p.username}: I follow you and fight any monster that comes close.`
  },

  async give ({ item, count, player }) {
    const p = findPlayer(player)
    const name = String(item || '').toLowerCase().replace(/\s+/g, '_')
    const it = bot.inventory.items().find(i => i.name === name || i.name.includes(name))
    if (!it) throw new Error(`I have no ${item}. I have: ${JSON.stringify(inventory())}`)
    stopAll(); resetMoves()
    await bot.pathfinder.goto(new goals.GoalNear(p.entity.position.x, p.entity.position.y, p.entity.position.z, 2))
    await bot.lookAt(p.entity.position.offset(0, 1.6, 0))
    const n = Math.min(it.count, Number(count) || it.count)
    await bot.toss(it.type, null, n)
    return `Gave ${n} ${it.name} to ${p.username}.`
  },

  async craft ({ item, count = 1 }) {
    need()
    const name = String(item || '').toLowerCase().replace(/\s+/g, '_')
    const info = bot.registry.itemsByName[name]
    if (!info) throw new Error(`I do not know an item called "${item}".`)
    const tableBlock = bot.registry.blocksByName.crafting_table
    const table = bot.findBlock({ matching: tableBlock.id, maxDistance: 32 })
    let recipes = bot.recipesFor(info.id, null, 1, null)
    let useTable = null
    if (!recipes.length && table) { recipes = bot.recipesFor(info.id, null, 1, table); useTable = table }
    if (!recipes.length) {
      throw new Error(`I cannot craft ${name} now: missing materials${table ? '' : ' or a crafting table near me'}. ` +
        `I have: ${JSON.stringify(inventory())}`)
    }
    if (useTable) await bot.pathfinder.goto(new goals.GoalNear(useTable.position.x, useTable.position.y, useTable.position.z, 2))
    await bot.craft(recipes[0], Number(count) || 1, useTable)
    return `Crafted ${count} ${name}.`
  },

  async equip ({ item }) {
    need()
    if (!item || item === 'best') { const w = await equipBest('weapon'); await equipBest('armor'); return `Equipped ${w || 'no weapon'} and my best armor.` }
    const name = String(item).toLowerCase().replace(/\s+/g, '_')
    const it = bot.inventory.items().find(i => i.name === name || i.name.includes(name))
    if (!it) throw new Error(`I have no ${item}.`)
    await bot.equip(it, 'hand')
    return `Holding ${it.name}.`
  },

  async eat () {
    need()
    const foods = bot.registry.foodsByName || {}
    const food = bot.inventory.items().find(i => foods[i.name])
    if (!food) throw new Error('I have no food.')
    await bot.equip(food, 'hand'); await bot.consume()
    return `Ate ${food.name}. Food is ${bot.food}/20.`
  },

  async sleep () {
    need()
    const bed = bot.findBlock({ matching: b => bot.isABed(b), maxDistance: 32 })
    if (!bed) throw new Error('There is no bed within 32 blocks.')
    await bot.pathfinder.goto(new goals.GoalNear(bed.position.x, bed.position.y, bed.position.z, 2))
    await bot.sleep(bed)
    return 'Sleeping in the bed.'
  },

  async say ({ text }) { need(); bot.chat(String(text).slice(0, 250)); return 'Said it in the chat.' },

  async look () {
    need()
    const around = {}
    const p = bot.entity.position
    for (let dx = -6; dx <= 6; dx += 2) {
      for (let dy = -3; dy <= 3; dy++) {
        for (let dz = -6; dz <= 6; dz += 2) {
          const b = bot.blockAt(p.offset(dx, dy, dz))
          if (b && b.name !== 'air' && b.name !== 'cave_air') around[b.name] = (around[b.name] || 0) + 1
        }
      }
    }
    const top = Object.entries(around).sort((a, b) => b[1] - a[1]).slice(0, 12).map(([n]) => n)
    return { ...status(), blocks_around: top }
  }
}

// guard mode: fight any hostile mob within 10 blocks of me
function guardTick () {
  if (!guarding || !bot || !bot.entity || bot.pvp.target) return
  const enemy = bot.nearestEntity(e => HOSTILE.has(e.name) && e.position.distanceTo(bot.entity.position) < 10)
  if (enemy) {
    bot.pvp.attack(enemy)
    bot.once('stoppedAttacking', () => {
      if (guarding) { const p = bot.players[guarding]; if (p && p.entity) bot.pathfinder.setGoal(new goals.GoalFollow(p.entity, 3), true) }
    })
  }
}

// in-game chat: "jarvis follow me", "jarvis mine iron 5", "jarvis guard me", "jarvis stop"
async function onChat (who, msg) {
  if (!bot || who === bot.username) return
  note(`${who} said: ${msg}`)
  const m = msg.toLowerCase().match(/^(jarvis|j)[,:]?\s+(.*)$/)
  if (!m) return
  const words = m[2].trim().split(/\s+/)
  const verb = words[0]
  let call = null
  if (verb === 'help') return bot.chat('jarvis follow me / come / stop / guard me / mine <block> <n> / attack / give <item> / eat / sleep / status')
  if (verb === 'follow') call = ['follow', { player: who }]
  else if (verb === 'come' || verb === 'here') call = ['come', { player: who }]
  else if (verb === 'stop' || verb === 'stay') call = ['stop', {}]
  else if (verb === 'guard' || verb === 'protect') call = ['guard', { player: who }]
  else if (['mine', 'collect', 'get', 'chop', 'gather'].includes(verb)) {
    const n = Number(words[words.length - 1])
    const block = (isNaN(n) ? words.slice(1) : words.slice(1, -1)).join('_')
    call = ['collect', { block, count: isNaN(n) ? 8 : n }]
  } else if (verb === 'attack' || verb === 'kill' || verb === 'fight') call = ['attack', { mob: words.slice(1).join('_') || null }]
  else if (verb === 'give') call = ['give', { item: words.slice(1).join('_'), player: who }]
  else if (verb === 'eat') call = ['eat', {}]
  else if (verb === 'sleep') call = ['sleep', {}]
  else if (verb === 'status') { const s = status(); return bot.chat(`HP ${s.health} food ${s.food}, ${s.task}`) }
  if (!call) return bot.chat('I did not understand. Say "jarvis help".')
  try { const r = await actions[call[0]](call[1]); bot.chat(typeof r === 'string' ? r.slice(0, 200) : 'Done.') } catch (e) { bot.chat(e.message.slice(0, 200)) }
}

// ------------------------------------------------------------------ the little web server Jarvis talks to
const server = http.createServer((req, res) => {
  const send = (code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(obj)) }
  if (req.method === 'GET' && req.url === '/ping') return send(200, { ok: true })
  if (req.method !== 'POST' || req.url !== '/cmd') return send(404, { ok: false, error: 'not found' })
  let body = ''
  req.on('data', c => { body += c; if (body.length > 1e5) req.destroy() })
  req.on('end', async () => {
    let cmd
    try { cmd = JSON.parse(body || '{}') } catch (e) { return send(400, { ok: false, error: 'bad JSON' }) }
    const fn = actions[cmd.action]
    if (!fn) return send(400, { ok: false, error: `unknown action ${cmd.action}. Known: ${Object.keys(actions).join(', ')}` })
    // long jobs (walking, collecting) answer at once and keep going; Jarvis can ask 'status' later
    const longJob = ['collect', 'goto', 'come', 'craft', 'give', 'sleep'].includes(cmd.action) && !cmd.wait
    const run = fn(cmd).then(r => ({ ok: true, result: r }), e => ({ ok: false, error: String(e && e.message || e) }))
    if (longJob) {
      const quick = await Promise.race([run, new Promise(resolve => setTimeout(() => resolve(null), 8000))])
      if (quick) return send(200, quick)
      run.then(r => note(`DONE ${cmd.action}: ${r.ok ? (typeof r.result === 'string' ? r.result : 'done') : r.error}`))
      return send(200, { ok: true, result: `Started: ${task}. It keeps going in the game by itself and I announce when it is ` +
        'finished. Do NOT wait or check the status now: tell the user it is under way and end your turn.' })
    }
    send(200, await run)
  })
})
server.listen(PORT, '127.0.0.1', () => console.log(`[mc] Jarvis Minecraft bot ready on 127.0.0.1:${PORT}`))
process.on('unhandledRejection', e => note('error: ' + String(e && e.message || e)))
