// Optional real-browser smoke test. Run locally with Playwright and Chromium available.
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const assert = require("node:assert/strict");
const path = require("node:path");

async function withRoom(test, seats=3) {
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const child = spawn(python, ["-m", "spirepilot", "room", "--seats", String(seats), "--seed", "test",
    "--bind", "127.0.0.1", "--port", "0"], {cwd:path.resolve(__dirname, ".."), stdio:["ignore","pipe","inherit"]});
  const exit = new Promise(resolve => child.once("exit", resolve));
  let timer;
  try {
    const [url, invite] = await new Promise((resolve, reject) => {
      let output = "";
      timer = setTimeout(()=>reject(new Error("Timed out waiting for the host")), 180000);
      child.once("error", reject);
      child.once("exit", code=>reject(new Error("Host exited early: "+code)));
      child.stdout.setEncoding("utf8");
      child.stdout.on("data", chunk=>{
        output += chunk;
        const lines = output.split("\n");
        if (lines.length < 3) return;
        resolve(lines.slice(0,2).map(line=>line.trim().split(/\s+/).at(-1)));
      });
    });
    clearTimeout(timer);
    if (seats>1) assert.notEqual(url,invite);
    return await test(url,invite);
  } finally {
    clearTimeout(timer);
    if (child.pid && child.exitCode===null) {
      child.kill("SIGINT");
      const guard = setTimeout(()=>child.kill("SIGKILL"), 6000);
      await exit;
      clearTimeout(guard);
    }
  }
}

async function join(page, name, hero) {
  await page.fill("#name",name);
  await page.click("[data-hero="+hero+"]");
  await page.click("#join");
  await page.waitForSelector("#edit");
}

async function main() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_PATH || undefined});
  const errors = [];
  async function shot(page, name) {
    if (process.env.SPIREPILOT_SHOTS) {
      await page.screenshot({path:path.join(process.env.SPIREPILOT_SHOTS,name+".png"),fullPage:true});
    }
  }
  async function create(width) {
    const page = await browser.newPage({viewport:{width,height:850}});
    page.setDefaultTimeout(15000);
    page.on("pageerror", err=>errors.push(err.message));
    return page;
  }
  try {
    await withRoom(async url=>{
      const a = await create(1200);
      await a.goto(url);
      await a.click("[data-hero=Regent]");
      assert.equal(await a.locator(".hero").count(),6);
      assert.equal(await a.locator(".style-tags span").count(),4);
      assert((await a.locator(".style-tags").innerText()).includes("无色"));
      await shot(a,"single");
      await a.setViewportSize({width:375,height:850});
      await shot(a,"single-mobile");
      assert(await a.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await a.click("#solo-watch");
      await a.waitForSelector(".enemy");
      await a.waitForFunction(()=>state.history.some(h=>h.simulations>0));
      await a.click('[data-bot="1"]');
      await a.waitForSelector(".choice:enabled");
      assert.equal(await a.locator(".lane").count(),5);
      assert.equal(await a.locator("#link").count(),0);
      assert(await a.evaluate(()=>!state.aiError && document.documentElement.scrollWidth<=innerWidth));
      await a.setViewportSize({width:1220,height:900});
      await shot(a,"single-battle");
      const turn = await a.evaluate(()=>state.frame.id);
      await a.click(".choice:enabled");
      await a.waitForFunction(id=>state.frame.id>id,turn);
      await a.click("#until-reward");
      await a.waitForSelector(".projection", {timeout:45000});
      assert(await a.evaluate(()=>state.frame.kind==="reward" && !state.seats[0].bot && !state.seats[0].stopAtReward));
      assert((await a.locator(".suggest").innerText()).includes("建议"));
      assert.equal(await a.locator(".projection.favored").count(),1);
      assert.equal(await a.locator("#skip").count(),0);
      assert(await a.evaluate(()=>Math.abs(state.profile.draft.options.reduce((n,x)=>n+x.policy,0)-1)<.001));
      await shot(a,"single-reward");
      await a.setViewportSize({width:375,height:850});
      assert(await a.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await a.click(".choice:enabled");
      await a.waitForFunction(()=>state.frame.kind!=="reward" || state.pending);
      await a.close();
    },1);
    await withRoom(async (url, invite)=>{
      const a = await create(1250), b = await create(390), c = await create(350);
      await a.goto(url);
      await join(a,"房主","Ironclad");
      await a.selectOption('[data-config="4"]',"Fool");
      await a.waitForFunction(()=>!busy && state.seats[3].hero==="Fool");
      await a.selectOption('[data-strategy="3"]',"ppo");
      await a.waitForFunction(()=>!busy && state.seats[2].strategy==="ppo");
      await a.click("#start");
      await a.waitForSelector(".choice:enabled");
      assert.equal((await a.locator(".mix").innerText()).trim(),"1 人 + 3 AI");
      await a.click(".choice:enabled");
      await a.waitForSelector(".route svg");
      await a.click(".choice:enabled");
      await a.waitForSelector(".enemy");
      const firstBattleTurn = await a.evaluate(()=>state.frame.id);
      await a.click(".choice:enabled");
      await a.waitForFunction(id=>state.frame.id>id && state.frame.seat===1 && !state.pending &&
        [2,3,4].every(n=>state.history.some(h=>h.seat===n && h.id>id && h.strategy)),firstBattleTurn);
      const before = await a.evaluate(()=>[state.game,state.frame.id,state.frame.party[3]]);
      await b.goto(invite);
      await b.waitForSelector('[data-claim="4"]');
      await shot(b,"takeover");
      await b.fill("#name","北辰");
      await b.click('[data-claim="4"]');
      await b.waitForSelector("#own");
      assert.deepEqual(await b.evaluate(()=>[state.game,state.frame.id,state.frame.party[3]]),before);
      await a.waitForFunction(()=>document.querySelector(".mix").textContent==="2 人 + 2 AI");
      await shot(a,"party");
      await c.goto(invite);
      await c.waitForSelector('[data-claim="2"]');
      assert.equal(await c.locator('[data-claim="4"]').count(),0);
      await a.click(".choice:enabled");
      await b.waitForSelector(".choice:enabled");
      await b.reload();
      await b.waitForSelector(".choice:enabled");
      assert(await b.evaluate(()=>state.me===4 && state.frame.seat===4 && state.frame.party[3].hero==="Fool"));
      assert(await a.evaluate(()=>!state.aiError));
      b.once("dialog",d=>d.accept());
      await b.click('[data-release="4"]');
      await c.waitForSelector('[data-claim="4"]');
      await a.waitForFunction(()=>document.querySelector(".mix").textContent==="1 人 + 3 AI");
      await Promise.all([a.close(),b.close(),c.close()]);
    },4);
    const saved = await withRoom(async (url, invite) => {
      const a = await create(1200), b = await create(390), c = await create(360);
      try {
        await Promise.all([a.goto(url),b.goto(invite)]);
        await a.waitForSelector(".qr");
        assert.equal(await a.inputValue("#link"),invite);
        await join(a,"橙子","Ironclad");
        await join(b,"Guest","Silent");
        await b.reload();
        await b.waitForSelector("#edit");
        for (const hero of ["Regent","Defect"]) {
          await a.selectOption('[data-config="3"]', hero);
          await b.waitForSelector(".member:nth-of-type(4) .info small");
          await b.waitForFunction(expected=>document.querySelectorAll(".member")[2].textContent.includes(expected),
            hero==="Regent"?"储君":"故障机器人");
        }
        await a.click("#start");
        await a.waitForSelector(".choice:enabled");
        assert.equal(await b.locator(".choice:enabled").count(),0);
        await a.click(".choice:enabled");
        await b.click(".choice:enabled");
        await a.waitForSelector(".route svg");
        await a.click(".choice:enabled");
        await a.waitForSelector(".enemy");
        await b.waitForSelector(".enemy");
        assert.equal(await b.locator("#save").count(),0);
        await a.click(".choice:enabled");
        await b.waitForSelector(".choice:enabled");
        await b.click('[data-bot="2"]');
        await a.waitForSelector(".choice:enabled");
        await b.click('[data-bot="2"]');
        await b.waitForFunction(()=>document.querySelector('[data-bot="2"]').textContent==="托管");
        await a.click(".choice:enabled");
        await b.waitForSelector(".choice:enabled");
        await b.reload();
        await b.waitForSelector(".choice:enabled");
        await c.goto(invite);
        await c.fill("#name","Late joiner");
        await c.click('[data-claim="3"]');
        await c.waitForSelector("#own");
        assert.equal(await c.locator(".choice:enabled").count(),0);
        await b.click(".choice:enabled");
        await c.waitForSelector(".choice:enabled");
        await c.reload();
        await c.waitForSelector(".choice:enabled");
        for (const page of [a,b,c]) {
          assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
        }
        c.on("dialog", dialog=>dialog.accept());
        await c.click('[data-release="3"]');
        await c.waitForSelector('[data-claim="3"]');
        await a.waitForSelector(".choice:enabled");
        const enemy = await a.locator(".enemy").allInnerTexts();
        const download = a.waitForEvent("download");
        await a.click("#save");
        const stream = await (await download).createReadStream();
        const chunks = [];
        for await (const chunk of stream) chunks.push(chunk);
        const file = Buffer.concat(chunks);
        assert(!file.toString().includes("Guest"));
        assert(!file.toString().includes(invite.split("#")[1]));
        return {file,enemy};
      } finally { await Promise.all([a.close(),b.close(),c.close()]); }
    });
    await withRoom(async (url, invite)=>{
      const a = await create(1200), b = await create(390);
      await a.goto(url);
      await join(a,"新房主","Regent");
      await a.setInputFiles("#restore",{name:"room.json",mimeType:"application/json",buffer:saved.file});
      await a.waitForSelector("#clear");
      await b.goto(invite);
      await b.fill("#name","回来的队友");
      await b.click('[data-claim="2"]');
      await b.waitForSelector(".me");
      await a.click("#start");
      await a.waitForSelector(".choice:enabled");
      assert.deepEqual(await a.locator(".enemy").allInnerTexts(),saved.enemy);
      await a.click(".choice:enabled");
      await b.waitForSelector(".choice:enabled");
      await a.close();
      await b.close();
    });
    assert.deepEqual(errors,[]);
    console.log("Solo AI, live profiles, 1+3, 2+2, takeover, reconnect, save and restore passed.");
  } finally { await browser.close(); }
}
main().catch(error=>{ console.error(error.stack.replace(/#[\w-]{10,}/g,"#redacted")); process.exitCode=1; });
