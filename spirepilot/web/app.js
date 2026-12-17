"use strict";
const $ = id => document.getElementById(id);
const escapeText = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function clean(text) {
  const value = (text || "").replace(/\[img[^\]]*\]([^\[]*)\[\/img\]/g, (_,asset)=>
    asset.endsWith("/star_icon.png")?"★":asset.endsWith("_energy_icon.png")?"⚡":"◇");
  return escapeText(value.replace(/\[\/?[\w#=.-]+\]/g,""));
}
const names = {
  Ironclad:"铁甲战士", Silent:"静默猎手", Defect:"故障机器人", Regent:"储君", Necrobinder:"亡灵契约师", Fool:"愚者",
  route:"选择路线", battle:"战斗", event:"事件", reward:"卡牌奖励", camp:"休息处", store:"商店",
  treasure:"宝箱", select:"选择卡牌", Monster:"普通战斗", Elite:"精英战", Unknown:"未知房间", Shop:"商店",
  RestSite:"休息处", Treasure:"宝箱", Boss:"首领", HEAL:"休息回血", SMITH:"升级卡牌", MEND:"治疗队友",
  "End turn":"结束回合", Leave:"离开", Remove:"移除卡牌", sphere:"水晶球",
  Attack:"攻击", Buff:"增益", Defend:"格挡", Debuff:"减益", Sleep:"睡眠", Stun:"眩晕", Summon:"召唤",
  StatusCard:"添加状态牌", MultiAttack:"多段攻击", StrongDebuff:"强力减益", DefendBuff:"格挡并强化",
  DeathBlow:"致命攻击", UnknownIntent:"未知意图", Escape:"逃跑", Heal:"治疗", CardDebuff:"干扰卡牌",
  DefendDebuff:"格挡并削弱", AttackDebuff:"攻击并削弱", AttackBuff:"攻击并强化"
};
const tr = x => escapeText(Object.hasOwn(names,x) ? names[x] : x);
const paths = {
  Ironclad:"M16 3 28 8v9L16 30 4 17V8z M16 9v14M10 14h12",
  Silent:"M5 26Q2 8 27 4Q27 28 5 26ZM5 26 20 12M13 18v-6M13 18h7",
  Defect:"M16 2 28 9v14l-12 7L4 23V9z M16 10 22 16 16 22 10 16z",
  Regent:"M4 9l6 6 6-11 6 11 6-6-3 14H7z M9 28h14",
  Necrobinder:"M22 4a13 13 0 1 0 6 18A14 14 0 0 1 22 4ZM19 13h8M23 9v8",
  Fool:"M6 6q18-3 20 20L6 6Zm0 20L26 6M19 6h7v7M6 20l6 6"
};
function icon(hero) {
  return `<span class="icon ${hero}"><svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="${paths[hero]}"/></svg></span>`;
}
const scene = `<svg viewBox="0 0 1140 200" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs><linearGradient id="sky"><stop stop-color="#213144"/><stop offset=".5" stop-color="#35495a"/><stop offset=".87" stop-color="#bb8166"/><stop offset="1" stop-color="#545567"/></linearGradient></defs>
  <rect width="1140" height="200" fill="url(#sky)"/><circle cx="866" cy="91" r="63" fill="#ffdb93"/>
  <path fill="#685c61" d="m432 200 159-126 41 23 69-54 86 88 39-24 104 25 83-92 56 48 71-58v170z"/>
  <path fill="#344354" d="m346 200 177-100 25 15 50-31 121 84 42-38 81 28 72-61 84 39 142-93v157z"/>
  <path fill="#1a2838" d="m514 200 109-19 76-28 51 12 55-24 16-44 11 13 8-46 7 5 9-61 9 62 7-19 7 41 10-13 5 29 8-6 9 37 59 18 27-10 51 7 92-59v105z"/>
  <path fill="#eac084" d="M850 197l14-14-20-12 34-13-25-8 9-22 4 21 24 9-33 14 22 11-11 17zM853 76h4v17h-4zM870 104h4v10h-4z"/>
  <path fill="#142131" d="m1140 118-67 27-18-7-81 47-42 15h208zM0 172l207-28 108 17 89-17 200 56H0z"/>
  <g stroke="#f9d79e" stroke-width="1.5"><path d="M531 28v12m-6-6h12m185-9v9m-4-4h8m243 18v11m-5-5h10"/></g>
</svg>`;
const link = location.hash.slice(1);
const storageKey = "spirepilot:" + link;
let token = link;
let sphereTool = "Big", sphereCell = "";
try { token = localStorage.getItem(storageKey) || link; } catch { /* Storage may be disabled. */ }
let state, draft = "", hero, editing = false, selected = [], lastView = "", timer, busy = false;

function useSeat(value) {
  token = value;
  try {
    if (token === link) localStorage.removeItem(storageKey);
    else localStorage.setItem(storageKey, token);
  } catch { toast("浏览器未允许本地存储。请保留此页面。"); }
  lastView = "";
  editing = false;
  selected = [];
}
function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => $("toast").hidden = true, 3500);
}
async function api(op, params = {}) {
  const credential = token;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 7000);
  try {
    const res = await fetch(op==="restore" ? "/restore" : "/api", {method:"POST", headers:{"Content-Type":"application/json"},
      signal:controller.signal, body:JSON.stringify({token:credential, op, ...params})});
    const data = await res.json();
    if (!res.ok) {
      if (res.status === 401 && token === credential && token !== link) {
        useSeat(link);
        toast("席位已释放，可以重新加入");
      }
      throw Error(data.error || "请求失败");
    }
    return data;
  } finally { clearTimeout(timeout); }
}

const strategies = {hybrid:"PPO + MCTS",mcts:"MCTS 搜索",ppo:"PPO 策略",heuristic:"规则策略"};
function roster(s) {
  const people = s.seats.filter(a=>a.claimed && !a.bot).length;
  const count = people+" 人 + "+(s.seats.length-people)+" AI";
  const members = s.seats.map((a,i) => {
    const n = i+1, p = s.frame?.party[i], me = s.me === n;
    const active = s.status==="playing" && s.frame?.seat===n;
    const status = a.bot ? (a.claimed?"临时托管":"可接手") : !a.name ? "AI 补位" : a.online ? "在线" : "离线";
    const watch = s.status==="playing" && (s.host||me) && a.claimed;
    const release = n>1 && a.claimed && (me||s.host) &&
      (s.status==="lobby" || s.status==="playing" && (me || !a.online));
    const setup = s.status==="lobby" && s.host && s.me && !a.claimed && s.resume==null;
    const agent = s.me && (s.host || me) && (!a.claimed || a.bot || s.seats.length===1) && ["lobby","playing"].includes(s.status);
    return `<div class="member ${active?"active":""}">
      ${a.name||setup ? icon(a.hero) : '<span class="icon empty">+</span>'}
      <div class="info"><b>${escapeText(a.name || "空位 "+n)}</b>${me?'<span class="me">我</span>':""}
      <div><small>P${n} · ${tr(a.hero)} · ${active?"行动中 · ":""}${status}</small></div>
      ${p?`<progress max="${p.maxHp}" value="${p.hp}"></progress><small>HP ${p.hp}/${p.maxHp} · 格挡 ${p.block} · ${p.gold} G</small>`:""}</div>
      <div class="controls">
      ${setup?`<select aria-label="空位 ${n} 的 AI 角色" data-config="${n}">${s.heroes.map(h=>
        `<option value="${h}" ${h===a.hero?"selected":""}>${tr(h)}</option>`).join("")}</select>`:""}
      ${agent?`<select aria-label="P${n} 的 AI 策略" data-strategy="${n}">${Object.entries(strategies).map(([key,label])=>
        `<option value="${key}" ${a.strategy===key?"selected":""}>${label}</option>`).join("")}</select>`:""}
      ${watch?`<button class="tiny" data-bot="${n}">${a.bot?"接管":"托管"}</button>`:""}
      ${release?`<button class="tiny quiet" data-release="${n}">${me?"离座":"移出"}</button>`:""}
      </div></div>`;
  }).join("");
  return `<section class="panel"><div class="row"><h2>远征队</h2>
    <small class="mix">${s.seats[0].claimed ? count : s.seats.length+" 人房间"}</small></div>${members}
    ${s.seats.length===1 && s.me && s.status==="playing" ? `<button id="until-reward" class="tiny wide" aria-pressed="${s.seats[0].stopAtReward}">${s.seats[0].stopAtReward?"取消暂停，继续托管":"托管到下次选牌"}</button>`:""}
    ${s.aiError?`<p class="note">AI 已回退到规则策略。${escapeText(s.aiError)}</p>`:""}</section>`;
}
function nameField() {
  return `<label for="name">队内昵称</label>
    <input id="name" maxlength="16" placeholder="输入你的昵称" value="${escapeText(draft)}" autocomplete="off">`;
}
function invitation(s) {
  if (!s.host || s.seats.length===1) return "";
  const invite = location.origin + "/#" + s.invite;
  const qr = s.status === "lobby" || s.seats.some(a=>!a.claimed) ? inviteCode(invite) : "";
  return `<section class="panel share"><div><h2>邀请队友</h2>
    <div class="invite"><input readonly aria-label="队友邀请链接" id="link" value="${escapeText(invite)}">
    <button class="tiny" id="copy">复制链接</button></div>
    <p class="note">同一局域网的队友可${qr?"扫码或":""}打开此链接。请保管好房主地址。</p></div>${qr}</section>`;
}
function versionInfo(s) {
  return (s.build?.branch==="public-beta"?"PUBLIC BETA　":"")+escapeText(s.version||"");
}
let soloStrategy;
function soloLobby(s) {
  soloStrategy ||= s.seats[0].strategy;
  const labels = s.styles[hero] || [];
  return `<section class="banner">${scene}<div><div class="eyebrow">SOLO　/　${versionInfo(s)}</div>
    <h1>单人远征</h1><p>自己出牌，或观察 AI 怎样选牌、转型和战斗。</p></div></section>
    <div class="layout"><section class="panel solo"><div class="row"><h2>选择角色</h2><small>${s.heroes.length} 个职业</small></div>
      <div class="heroes">${s.heroes.map(h=>`<button data-hero="${h}" class="hero ${h===hero?"selected":""}"
        aria-pressed="${h===hero}">${icon(h)}${names[h]}</button>`).join("")}</div>
      <div class="row styles-title"><h3>${tr(hero)}的流派</h3><small>自动调整</small></div>
      <div class="style-tags">${labels.map(label=>`<span>${escapeText(label)}</span>`).join("")}</div>
      <p class="note">开局以均衡过渡为主。拿到核心卡牌或遗物后，AI 会根据当前牌组调整各流派的权重。</p>
    </section><section class="panel setup"><h2>出发准备</h2>
      <label for="solo-ai">托管策略</label><select id="solo-ai">${Object.entries(strategies).map(([key,label])=>
       `<option value="${key}" ${key===soloStrategy?"selected":""}>${label}</option>`).join("")}</select>
      <p class="note">${({hybrid:"按流派选择卡牌，战斗时结合搜索规划出牌。",mcts:"用未训练的流派偏好引导战斗搜索。",ppo:"由本地训练的流派专家共同选择动作。",heuristic:"仅用固定规则评估可选动作。"})[soloStrategy]}</p>
      <button class="primary wide" id="solo-watch">观察 AI 远征 →</button>
      <button class="wide load" id="solo-play">自己操作</button>
      <button id="import" class="wide load quiet">导入进度文件</button>
      <input type="file" id="restore" accept=".json,application/json" hidden>
      <p class="note">远征中可随时接管，或让 AI 继续。</p>
    </section></div>`;
}
function profile(s) {
  const p=s.profile, seat=s.seats[s.frame.seat-1];
  if (!p?.experts?.length || !["ppo","hybrid"].includes(seat.strategy)) return "";
  const top=p.experts.reduce((a,b)=>a.weight>=b.weight?a:b);
  const detail = top.id.endsWith(".open") ? "还在观察牌组，优先补齐攻防和过牌。" :
    `${escapeText(top.label)} · ${top.sources} 张启动牌，${top.payoffs} 张配合牌，${top.relics} 件相关遗物。`;
  return `<section class="panel profile"><div class="row"><h2>流派权重</h2><small>P${s.frame.seat} · ${tr(p.hero)}</small></div>
    <p class="note">${detail}</p><div class="lanes">${p.experts.map(x=>`<div class="lane ${x===top?"leading":""}">
      <span>${escapeText(x.label)}</span><meter min="0" max="1" value="${x.weight}"></meter>
      <span>${(100*x.weight).toFixed(1)}%</span></div>`).join("")}</div>
    ${p.draft?`<p class="suggest">建议 · ${clean(p.draft.name)}<br><small>贡献最大的专家　${escapeText(p.draft.expert)}</small></p>
      <small>选牌倾向来自当前策略。箭头只表示加入该牌后预计的流派权重变化。</small>`:""}
  </section>`;
}
function lobby(s) {
  if (s.resume!=null) return savedLobby(s);
  if (s.seats.length===1 && s.host) return soloLobby(s);
  const member = s.me && !editing;
  const full = !s.me && !s.host && s.seats.slice(1).every(a=>a.claimed);
  const setup = full ? '<h2>房间已满</h2><p class="note">有空位时会自动更新。</p>' :
    member ? `<div class="row"><h2>准备就绪</h2><button class="tiny" id="edit">更换角色</button></div>
      <p class="note">${s.host?"空位由本地 AI 补齐。可以分别设置角色和策略，朋友开局后也能扫码接手。":"等待房主开始。刷新或重新打开同一链接可以回到本席位。"}</p>
      ${s.host?`<button class="primary wide" id="start">开始远征 →</button>
      <button id="import" class="wide load">导入进度文件</button>
      <input type="file" id="restore" accept=".json,application/json" hidden>`:""}` :
    `<h2>选择角色</h2>${nameField()}
      <div class="caption">职业</div><div class="heroes">${s.heroes.map(h =>
        `<button data-hero="${h}" class="hero ${hero===h?"selected":""}" aria-pressed="${hero===h}">${icon(h)}${names[h]}</button>`).join("")}</div>
      <button class="primary wide" id="join">${editing?"保存":s.host?"房主入座":"加入远征队"} →</button>`;
  return `<section class="banner">${scene}<div><div class="eyebrow">CO-OP　/　${s.seats.length} 人房间　${versionInfo(s)}</div>
    <h1>组建远征队</h1><p>每人一副牌，轮流行动，<span>一起爬塔。</span></p></div></section>
    <div class="layout"><div class="stack"><section class="panel">${setup}</section>
    ${invitation(s)}</div>${roster(s)}</div>`;
}
function lateJoin(s) {
  const free = s.seats.map((a,i)=> a.claimed ? "" :
    `<button data-claim="${i+1}" class="wide claim"><span>接手 P${i+1} · ${tr(a.hero)}</span>
      <small>${a.maxHp?`HP ${a.hp}/${a.maxHp}`:""} →</small></button>`).join("");
  return `<div class="layout"><section class="panel"><h2>远征正在进行</h2>
    ${free?`<p class="note">接手后保留角色的生命、手牌、遗物和爬塔进度。离座后 AI 会继续行动。</p>${nameField()}${free}`:
    '<p class="note">暂无空位，队友离座后可直接加入。</p>'}</section>${roster(s)}</div>`;
}
function mapPreview(f) {
  const d = f.detail;
  if (f.kind !== "route" || !d?.map?.length) return "";
  const byPoint = new Map(d.map.map(p => [[p.x,p.y].join(), p]));
  let current = f.choices.map((a,i) => {
    const [x,y] = a.text.split(",").map(Number);
    return {x,y,room:a.name,index:i+1};
  });
  // Show only reachable rooms, looking five rows beyond the captain.
  const nodes = [], edges = [];
  for (let row = 1; row <= 5 && current.length; row++) {
    const next = new Map();
    for (const node of current) {
      nodes.push({...node,row});
      if (row===5) continue;
      for (const [x,y] of byPoint.get([node.x,node.y].join())?.exits || []) {
        next.set([x,y].join(),byPoint.get([x,y].join()) || {x,y,room:"Boss"});
        edges.push({from:node.x,to:x,row});
      }
    }
    current = [...next.values()];
  }
  const maxRow = Math.max(...nodes.map(n=>n.row));
  const xPos = x=>24+x*48, yPos = row=>22+(maxRow-row)*38;
  const labels = {Monster:"战", Elite:"精", Boss:"王", Unknown:"?", Shop:"商", Treasure:"宝", RestSite:"休"};
  const lines = edges.map(e=>`<path d="M${xPos(e.from)} ${yPos(e.row)} L${xPos(e.to)} ${yPos(e.row+1)}"/>`).join("");
  const points = nodes.map(n=>`<g transform="translate(${xPos(n.x)} ${yPos(n.row)})">
      <title>${tr(n.room)} (${n.x},${n.y})</title><circle r="13" class="${n.index?"next":"further"}"/>
      <text y="4">${n.index || labels[n.room] || "·"}</text></g>`).join("");
  return `<div class="route"><svg role="img" aria-label="从下往上，数字对应下方的路线按钮" viewBox="0 0 336 ${maxRow*38+6}">
    <g stroke="#596c83" stroke-width="1.5">${lines}</g>${points}</svg>
    <small>由下往上 · 数字对应选项 · 战 普通　精 精英　商 商店　宝 宝箱　休 休息</small></div>`;
}
function inventory(player) {
  return [["牌组",player.deck],["遗物",player.relics],["药水",player.potions]].map(([title,list])=>
    `<p><strong>${title}</strong>　${list.map(clean).join(" · ")||"—"}</p>`).join("");
}
function skills(p) {
  const chips = (p.powers||[]).map(a=>clean(a.name)+" "+a.amount);
  for (const pet of p.pets || []) chips.push(clean(pet.name)+" HP "+pet.hp);
  if (p.orbs?.length) chips.push("充能球 "+p.orbs.map(clean).join(" · "));
  return chips.length?`<p class="note effects">${chips.join("　")}</p>`:"";
}
function ownCards(s) {
  const own = s.frame.party[s.me-1];
  return `<section class="panel"><h2>我的角色 · ${tr(own.hero)}</h2>
    ${own.hand?`<p class="note">能量 ${own.energy}　星能 ${own.stars}　抽牌堆 ${own.draw}　弃牌堆 ${own.discard}</p>
    <p class="hand">${own.hand.map(clean).join(" · ")||"暂无手牌"}</p>`:""}${skills(own)}
    <details id="own"><summary>我的牌组 (${own.deckSize})、遗物和药水</summary>${inventory(own)}</details></section>`;
}
function preview(a) {
  const fields = [];
  if (a.previewDamage!=null) fields.push("伤害 "+a.previewDamage);
  if (a.previewBlock!=null) fields.push("格挡 "+a.previewBlock);
  return fields.length?`<small class="preview">预览 · ${fields.join(" · ")}</small>`:"";
}
function projection(option, recommended) {
  if (!option) return "";
  const percentage = v => (100*v).toFixed(1)+"%";
  const change = option.expert ? `<br>${escapeText(option.expert)}　${percentage(option.before)} → ${percentage(option.after)}` : "";
  return `<small class="projection${recommended?" favored":""}">${recommended?"推荐 · ":""}选牌倾向 ${percentage(option.policy)}${change}</small>`;
}
function rewardOptions(f, draft) {
  // The game may present a named skip in addition to the empty selection.
  // Offer a single button and show the total policy weight for skipping.
  if (f.kind!=="reward" || f.min!==0) return {draft,skip:f.min===0};
  const index=f.choices.findIndex(x=>x.op==="alternative" && /^(跳过|skip)$/i.test(x.name.trim()));
  if (index===-1 || !draft) return {draft,skip:index===-1};
  const empty=draft.options.find(x=>x.index===null)?.policy || 0;
  const options=draft.options.map(x=>x.index===index ? {...x,policy:x.policy+empty}:x);
  return {draft:{...draft,options,pick:draft.pick.length?draft.pick:[index]},skip:false};
}
function choice(a,i,f,mine,draft) {
  const target = a.target == null ? a.ally?" → P"+a.ally:"" : " → #"+(a.target+1);
  const title = (a.op==="potion"?"药水 · ":"")+tr(a.name)+target;
  const sub = a.slot ? `<span class="slot">手牌 ${a.slot}</span>` : "";
  const details = f.kind==="route" ? "位置 "+clean(a.text) : clean(a.text);
  return `<button class="choice ${selected.includes(i)?"selected":""} ${a.op==="end"?"end":""}" data-pick="${i}" ${mine?"":"disabled"}>
    ${f.kind==="battle"?"":`<span class="idx">${i+1}</span>`}<span><b>${title}</b>
    ${a.cost!=null?`<span class="gold"> ${a.cost}${f.kind==="store"?"G":"E"}</span>`:""}
    ${a.stars?`<span class="gold"> ★${a.stars}</span>`:""}${sub}
    ${details?`<small>${details}</small>`:""}${preview(a)}
    ${projection(draft?.options?.find(x=>x.index===i),draft?.pick?.[0]===i)}</span></button>`;
}
function game(s) {
  const f = s.frame;
  if (s.status==="error" || s.status==="done") {
    const title = s.status==="error"?"远征中断":f?.detail?.won?"远征胜利":"远征结束";
    return `<section class="banner">${scene}<div><h1>${title}</h1>
      <p>${f?`第 ${f.act} 幕 · ${f.floor} 层 · ${f.id-1} 步`:""}</p></div></section>
      <div class="layout"><div class="panel"><p>${escapeText(s.error || (s.host?"本局已结算。":"等待房主返回房间。"))}</p>
      ${s.host?'<button class="primary wide" id="restart">返回房间</button>':""}</div>${roster(s)}</div>`;
  }
  if (!f && s.status==="loading") return '<section class="panel">'+(s.resume!=null?"正在核对并恢复 "+s.resume+" 步操作…":"正在加载游戏…")+"</section>";
  if (!s.me || !f) return lateJoin(s);
  const active = s.seats[f.seat-1], d = f.detail || {}, p = f.party[f.seat-1];
  const mine = f.seat===s.me && !active.bot && !s.pending;
  const enemies = (d.enemies || []).map((e,i) =>
    `<div class="enemy"><div class="row"><b>#${i+1}　${escapeText(e.name)}</b><span>HP ${e.hp}　格挡 ${e.block}</span></div>
    <span class="attack">${(e.intents||[]).map(a=>tr(a.type)+(a.damage?" "+a.damage:"")).join(" · ")}</span>
    <small>${e.powers.map(a=>clean(a.name)+" "+a.amount).join(" · ")}</small></div>`).join("");
  const reward=rewardOptions(f, ["ppo","hybrid"].includes(active.strategy)?s.profile?.draft:null);
  const choices = optionsFor(f, mine, reward.draft);
  const turn = s.pending?"正在结算…":mine?"轮到你了":escapeText(active.name)+" 行动中";
  return `<div class="layout"><section class="panel">
    <div class="row heading"><div class="eyebrow">第 ${f.act} 幕　/　${f.floor} 层　·　${tr(f.kind)}</div>
      ${s.host?`<button class="tiny" id="save" ${s.pending?"disabled":""}>保存进度</button>`:""}</div>
    <div class="row"><h2>${turn}</h2><small>P${f.seat} · 步骤 ${f.id}</small></div>
    ${d.name?`<h3 class="gold">${clean(d.name)}</h3>`:""}
    ${d.vote?`<p class="note">${d.vote.total===1?"团队事件 · 由领队 P"+d.vote.leader+" 确认":"团队投票 · 第 "+d.vote.number+"/"+d.vote.total+" 票 · 票数相同按领队 P"+d.vote.leader+" 的选择决定"}</p>`:""}
    ${d.text?`<p class="event">${clean(d.text)}</p>`:""}
    <div class="badges">${d.round?`<span class="badge">回合 ${d.round}</span><span class="badge gold">能量 ${d.energy}${d.arrowSlots?" · 箭矢 "+d.arrows+"/"+d.arrowSlots:" · 星能 "+d.stars}</span>`:""}
    <span class="badge">HP ${p.hp}/${p.maxHp}</span><span class="badge">格挡 ${p.block}</span><span class="badge">${p.gold} G</span></div>
    ${skills(p)}${enemies}${mapPreview(f)}
    ${d.hand?`<p class="note">手牌　${d.hand.map((v,i)=>(i+1)+" "+clean(v)).join(" · ")}</p>`:""}
    <div class="caption">${mine?"选择动作":s.pending?"等待结算":"等待队友"}${f.max>1?` · 选择 ${f.min}–${f.max} 张`:""}</div>
    <div class="options">${choices}</div>
    <div class="tools">${mine && f.max>1?`<button class="primary" id="confirm" ${selected.length<f.min?"disabled":""}>确认选择 (${selected.length})</button>`:""}${mine && reward.skip?'<button id="skip">跳过</button>':""}</div>
    </section><aside class="stack">${roster(s)}${profile(s)}${ownCards(s)}
    <section class="panel"><h2>最近行动</h2>
    ${s.history.slice(-6).reverse().map(x=>`<div class="log">${escapeText(x.name)}　${x.actions.map((name,i)=>tr(name)+escapeText(x.targets?.[i]||"")).join("、")||"跳过"}
      ${x.strategy?`<small>${x.fallback?"已回退 · ":""}${strategies[x.strategy]}${x.simulations?" · "+x.simulations+" 次模拟":""}</small>`:""}</div>`).join("")||'<p class="note">等待第一次行动</p>'}</section>
    ${invitation(s)}</aside></div>`;
}
function render() {
  const s = state;
  $("seed").textContent = "SEED " + s.seed;
  $("status").textContent = ({lobby:s.seats.length===1?"单人模式":"局域网房间",loading:"加载中",playing:"远征中",done:"已结束",error:"中断"})[s.status];
  const focused = document.activeElement?.id === "name", caret = $("name")?.selectionStart;
  const showOwn = $("own")?.open;
  $("app").innerHTML = s.status === "lobby" ? lobby(s) : game(s);
  if (focused && $("name")) {
    $("name").focus();
    if (caret!=null) $("name").setSelectionRange(caret,caret);
  }
  if (showOwn && $("own")) $("own").open=true;
}
async function refresh() {
  const before = token;
  const next = await api("state", {since:lastView});
  if (token !== before || next.unchanged || state && next.revision < state.revision) return;
  if (next.frame?.id!==state?.frame?.id || next.game!==state?.game) {
    selected=[];
    sphereCell="";
    if (next.frame?.kind!=="sphere" || next.frame?.seat!==state?.frame?.seat) sphereTool="Big";
  }
  if (next.status!=="lobby") editing=false;
  state=next;
  const first = state.host ? 0 : state.seats.findIndex((a,i)=>i>0 && !a.claimed);
  hero ||= state.seats[state.me?state.me-1:Math.max(0,first)].hero;
  lastView=next.view;
  render();
}
async function update(op, params) {
  await api(op, params);
  lastView = "";
  await refresh();
}
$("app").oninput = e => { if (e.target.id==="name") draft=e.target.value; };
$("app").onchange = async e => {
  if (e.target.id==="solo-ai") { soloStrategy=e.target.value;render();return; }
  if (e.target.id==="restore") {
    const file=e.target.files[0];
    if (!file || busy) return;
    e.target.value="";
    busy=true;
    try {
      if (file.size>1000000) throw Error("进度文件过大");
      const saved = JSON.parse(await file.text());
      if (state.seats.length===1 && !state.me) await api("join",{hero,name:"玩家"});
      if (state.seats.slice(1).some(a=>a.claimed) && !confirm("导入后，所有席位将使用保存时的角色。继续导入？")) return;
      await update("restore",{file:saved});
    } catch(err) {toast(err instanceof SyntaxError?"无法读取此进度文件":err.message);}
    finally {busy=false;}
    return;
  }
  const strategy = e.target.dataset.strategy;
  const n = strategy || e.target.dataset.config;
  if (!n || busy) return;
  busy=true;
  try {
    if (strategy) await update("strategy",{seat:+n,strategy:e.target.value});
    else await update("configure",{seat:+n,hero:e.target.value});
  }
  catch(err) { toast(err.message); render(); }
  finally { busy=false; }
};
$("app").onclick = async e => {
  const b=e.target.closest("button");
  if (!b || busy || b.disabled) return;
  busy=true;
  try {
    const s=state, data=b.dataset;
    if (data.tool) { sphereTool=data.tool; render(); return; }
    if (data.cell) { sphereCell=data.cell; render(); return; }
    if (b.id==="save") { await downloadCheckpoint();return; }
    if (b.id==="import") { $("restore").click();return; }
    if (data.hero) { hero=data.hero;render();return; }
    if (b.id==="edit") {
      editing=true;
      draft=s.seats[s.me-1].name;
      hero=s.seats[s.me-1].hero;
      render();
      return;
    }
    if (b.id==="copy") {
      $("link").select();
      try {
        if (navigator.clipboard) await navigator.clipboard.writeText($("link").value);
        else if (!document.execCommand("copy")) throw Error();
        toast("邀请链接已复制");
      } catch { toast("链接已选中，请手动复制"); }
      return;
    }
    if (b.id==="solo-play" || b.id==="solo-watch") {
      await api("join",{hero,name:"玩家"});
      await api("strategy",{seat:1,strategy:soloStrategy});
      await api("start",{autoplay:b.id==="solo-watch"});
    } else if (b.id==="join" || data.claim) {
      const result=await api("join",{hero,name:draft.trim(),seat:+data.claim,game:s.game});
      useSeat(result.token);
    } else if (["start","restart","clear"].includes(b.id)) {
      await api(b.id);
    } else if (b.id==="until-reward") {
      await api("bot",{seat:1,enabled:true,stopAtReward:!s.seats[0].stopAtReward});
    } else if (data.bot) {
      await api("bot",{seat:+data.bot,enabled:!s.seats[+data.bot-1].bot});
    } else if (data.release) {
      const self = +data.release===s.me;
      if (!confirm(self?"确定离座？其他人将可以加入此席位。":"确定移出此成员并释放席位？")) return;
      await api("release",{seat:+data.release});
      if (self) useSeat(link);
    } else if (data.pick!=null || b.id==="skip" || b.id==="confirm") {
      const i=+data.pick;
      if (data.pick!=null && s.frame.max>1) {
        if (selected.includes(i)) selected=selected.filter(x=>x!==i);
        else if (selected.length<s.frame.max) selected.push(i);
        render();
        return;
      }
      const pick=b.id==="skip"?[]:b.id==="confirm"?selected:[i];
      await api("act",{id:s.frame.id,game:s.game,pick});
    }
    lastView="";
    await refresh();
  } catch(err){toast(err.message);}
  finally{busy=false;}
};
async function poll(){
  try { if (!busy) await refresh(); }
  catch(err){
    if (!state) $("app").textContent=err.message;
    $("status").textContent="连接中断，正在重试";
    lastView="";
  }
  setTimeout(poll,450);
}
function divination(f, mine) {
  const d = f.detail, inventory = {P:"药", R:"遗", G:"金", X:"咒", C:"牌", ".":"", "?":"·"};
  const options = new Map(f.choices.map((a,i)=>[a.key+a.name,i]));
  const pick = options.get(sphereTool+sphereCell);
  const area = new Set(f.choices[pick]?.area || []);
  const board = [...d.cells].map((letter,index) => {
    const coord = String.fromCharCode(65+index%d.width) + (1+Math.floor(index/d.width));
    const hidden = letter==="?", chosen = coord===sphereCell;
    const classes = ["tile",hidden?"fog":letter==="X"?"curse":"clear",area.has(index)?"reveal":"",chosen?"origin":""];
    return `<button class="${classes.join(" ")}" aria-label="${coord} ${hidden?"迷雾":inventory[letter]||"空"}"
      data-cell="${coord}" ${mine&&hidden?"":"disabled"}>${inventory[letter]||""}</button>`;
  }).join("");
  return `<div class="crystal">
    <div class="row"><b class="gold">剩余 ${d.remaining} 次</b>
      <div class="modes">${["Big","Small"].map(mode=>`<button data-tool="${mode}"
        aria-pressed="${sphereTool===mode}" ${mine?"":"disabled"}>${mode==="Big"?"范围":"单格"}</button>`).join("")}</div>
    </div>
    <div class="board">${board}</div>
    <p class="note">遗物 · 选牌 · 药水 · 金币 · 诅咒</p>
    ${mine?`<button class="primary wide" data-pick="${pick??""}" ${pick==null?"disabled":""}>
      ${pick==null?"点选迷雾，预览范围":"揭开 "+sphereCell+" · "+area.size+" 格"}</button>`:""}
  </div>`;
}

function optionsFor(f, mine, draft) {
  if (f.kind==="sphere") return divination(f, mine);
  // Keep physical duplicates separate and show target-specific descriptions.
  const groups = new Map();
  f.choices.forEach((action, index) => {
    const group = action.slot && action.op==="play" ? "slot"+action.slot : "option"+index;
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push({action, index});
  });
  return [...groups.values()].map(items => {
    const a = items[0].action;
    if (items.length<2 || !items.every(item=>item.action.text===a.text)) {
      return items.map(item=>choice(item.action,item.index,f,mine,draft)).join("");
    }
    const individual = items.some(({action})=>preview(action)!==preview(a));
    const targets = items.map(({action,index}) => {
      const target = action.ally ? "P"+action.ally : "#"+(action.target+1);
      const forecast = individual&&action.stats?.Damage!=null?" · "+action.stats.Damage+"伤":"";
      return `<button class="choice aim" data-pick="${index}" aria-label="手牌 ${a.slot} ${tr(a.name)} → ${target}" ${mine?"":"disabled"}>→ ${target}${forecast}</button>`;
    }).join("");
    return `<article class="cardgroup"><b>${tr(a.name)}</b> <span class="gold">${a.cost}E${a.stars?" ★"+a.stars:""}</span>
      <span class="slot">手牌 ${a.slot}</span>
      <small>${clean(a.text)}</small>${individual?"":preview(a)}<div class="targets">${targets}</div></article>`;
  }).join("");
}
function savedLobby(s) {
  const open = s.seats.map((a,i)=>a.claimed?"":`<button class="wide" data-claim="${i+1}">加入 P${i+1} · ${tr(a.hero)}</button>`).join("");
  const setup = s.me ? `<p class="note">你将控制 P${s.me} · ${tr(s.seats[s.me-1].hero)}。每个席位保留原有角色和进度。${s.host?"空位由本地 AI 补齐。":"等待房主继续。"}</p>` :
    open ? nameField()+open : '<p class="note">目前没有空位</p>';
  return `<div class="layout"><div class="stack"><section class="panel">
    <div class="eyebrow">已导入进度　/　${s.resume} 步</div>
    <div class="row"><h2>继续远征</h2>${s.host?'<button class="tiny" id="clear">取消导入</button>':""}</div>
    ${setup}${s.host?'<button class="primary wide" id="start">恢复并继续 →</button>':""}
    </section>${invitation(s)}</div>${roster(s)}</div>`;
}
async function downloadCheckpoint() {
  const file = await api("save");
  const objectUrl = URL.createObjectURL(new Blob([JSON.stringify(file)],{type:"application/json"}));
  const a = document.createElement("a");
  a.href = objectUrl;
  a.download = `SpirePilot-${file.heroes.length}P-${file.moves.length}.json`;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(()=>URL.revokeObjectURL(objectUrl),30000);
  toast("已生成进度文件。下次开同人数的房间即可导入。");
}
window.addEventListener("hashchange",()=>location.reload());

poll();
