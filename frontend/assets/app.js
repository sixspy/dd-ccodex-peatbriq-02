/** 泥炭压砖燃料台 · 页内逻辑 */
(function () {
  const PAGE = document.body.dataset.page || "home";
  const main = document.getElementById("main");
  const flashEl = document.getElementById("flash");

  function flash(msg, kind) {
    if (!flashEl) return;
    flashEl.className = "flash " + (kind || "");
    flashEl.textContent = msg;
    flashEl.hidden = !msg;
  }

  function el(tag, cls, html) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  }

  function tableFrom(rows, cols) {
    if (!rows || !rows.length) return "<p class='muted'>暂无记录</p>";
    let h = "<table class='data'><thead><tr>";
    cols.forEach((c) => {
      h += `<th>${c.label}</th>`;
    });
    h += "</tr></thead><tbody>";
    rows.forEach((row) => {
      h += "<tr>";
      cols.forEach((c) => {
        const v = c.fmt ? c.fmt(row) : row[c.key];
        h += `<td>${v ?? ""}</td>`;
      });
      h += "</tr>";
    });
    h += "</tbody></table>";
    return h;
  }

  async function renderHome() {
    const [dash, meta] = await Promise.all([API.get("/api/dashboard"), API.get("/api/meta")]);
    const chain = (meta.trace_chain || [])
      .map((s) => `<span>${s}</span>`)
      .join("");
    main.innerHTML = `
      <div class="card"><h2>主链路追溯</h2><div class="chain">${chain}</div>
      <p class="muted">${meta.blurb || ""}</p></div>
      <div class="grid">
        <div class="card"><h2>湿基采掘</h2><div class="stat">${dash.cut.wet_tons_total}</div>
          <span class="muted">累计湿吨 · 已清塘 ${dash.cut.cleared_count}/${dash.cut.pit_count}</span></div>
        <div class="card"><h2>晾晒架次</h2><div class="stat">${dash.dry.open_racks}</div>
          <span class="muted">进行中 / 共 ${dash.dry.rack_total} 架</span></div>
        <div class="card"><h2>压砖机次</h2><div class="stat">${dash.press.batched_count}</div>
          <span class="muted">已结批</span></div>
        <div class="card"><h2>垛场余吨</h2><div class="stat">${dash.stack.remain_tons_total}</div>
          <span class="muted">垛位 ${dash.stack.stack_count}</span></div>
        <div class="card"><h2>累计发运</h2><div class="stat">${dash.ship.shipped_tons}</div>
          <span class="muted">扣垛吨</span></div>
        <div class="card"><h2>外置仪器</h2>
          <p>热量计：<span class="badge ${dash.calorimeter.linked ? "ok" : "warn"}">${dash.calorimeter.linked ? "已联" : "空桩"}</span></p>
          <p>含水仪：<span class="badge ${dash.moisture_meter.linked ? "ok" : "warn"}">${dash.moisture_meter.linked ? "已联" : "空桩"}</span></p>
        </div>
      </div>
      <div class="card heat-gate-card">
        <h2>热值送检闸门 · 发运合格章（peatbriq-02）</h2>
        <p class="muted">主链路：热值样未送检、回执未齐套，禁写发运合格章。本切口走路径一（共事务 + 送检合格章锁），草稿袋路径已永久关闭。</p>
        <div class="grid">
          <div class="card mini"><div class="stat">${dash.heat?.submission_count ?? 0}</div><span class="muted">送检样袋</span></div>
          <div class="card mini"><div class="stat">${dash.heat?.receipt_count ?? 0}</div><span class="muted">回执到齐</span></div>
          <div class="card mini"><div class="stat">${dash.heat?.awaiting_receipt_count ?? 0}</div><span class="muted">待回执样袋</span></div>
          <div class="card mini"><div class="stat">${dash.heat?.complete_batch_count ?? 0}</div><span class="muted">台账齐套批次</span></div>
          <div class="card mini"><div class="stat">${dash.heat?.stamped_count ?? 0}</div><span class="muted">已盖合格章</span></div>
        </div>
        <p><a class="btn-link" href="/heat.html">进入热值送检页登记样袋/回执并核台账 →</a></p>
      </div>
      <div class="card handbook"><h2>作业手册</h2><ul>
        ${(meta.handbook || []).map((b) => `<li><strong>${b.title}</strong> — ${b.body}</li>`).join("")}
      </ul></div>`;
  }

  async function renderCut() {
    const pits = await API.get("/api/pits");
    const ledgers = await API.get("/api/ledgers");
    const zones = await API.get("/api/ref/zones");
    const zoneOpts = zones.map((z) => `<option value="${z.zone}">${z.zone}</option>`).join("");
    main.innerHTML = `
      <div class="grid">
        <div class="card">
          <h2>新建采掘塘</h2>
          <form class="inline" id="form-pit">
            <label>塘号<input name="pit_code" required /></label>
            <label>采区<select name="zone_name">${zoneOpts}</select></label>
            <label>预报湿吨<input name="wet_reserve_t" type="number" step="0.1" required /></label>
            <label>备注<input name="note" /></label>
            <button type="submit">登记塘</button>
          </form>
        </div>
        <div class="card">
          <h2>湿基采掘单</h2>
          <form class="inline" id="form-ledger">
            <label>单号<input name="ledger_code" required /></label>
            <label>塘<select name="pit_id">${pits.map((p) => `<option value="${p.id}">${p.pit_code}</option>`).join("")}</select></label>
            <label>湿吨<input name="wet_tons" type="number" step="0.1" required /></label>
            <label>品级<input name="fibre_grade" value="混合" /></label>
            <button type="submit">登记湿吨</button>
          </form>
        </div>
      </div>
      <div class="card">
        <h2>采掘塘一览</h2>
        ${tableFrom(pits, [
          { key: "pit_code", label: "塘号" },
          { key: "zone_name", label: "采区" },
          { key: "wet_reserve_t", label: "余量预报" },
          {
            key: "cleared",
            label: "核清",
            fmt: (r) =>
              r.cleared
                ? "<span class='badge ok'>已清</span>"
                : "<span class='badge warn'>未清</span>",
          },
          { key: "operator", label: "工长" },
        ])}
        <p class="muted">未核清塘禁止挂晾晒架次。</p>
        <div id="pit-actions"></div>
      </div>
      <div class="card">
        <h2>采掘单</h2>
        ${tableFrom(ledgers, [
          { key: "ledger_code", label: "单号" },
          { key: "pit_code", label: "塘" },
          { key: "wet_tons", label: "湿吨" },
          { key: "fibre_grade", label: "纤维品级" },
          { key: "status", label: "状态" },
        ])}
      </div>`;
    const act = document.getElementById("pit-actions");
    pits
      .filter((p) => !p.cleared)
      .forEach((p) => {
        const b = el("button", "secondary", `核清 ${p.pit_code}`);
        b.type = "button";
        b.onclick = async () => {
          try {
            await API.post(`/api/pits/${p.id}/clear`, {});
            flash("已核清湿吨", "ok");
            renderCut();
          } catch (e) {
            flash(e.message, "err");
          }
        };
        act.appendChild(b);
      });
    document.getElementById("form-pit").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/pits", Object.fromEntries(fd));
        flash("采掘塘已登记", "ok");
        renderCut();
      } catch (e) {
        flash(e.message, "err");
      }
    };
    document.getElementById("form-ledger").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      const body = Object.fromEntries(fd);
      body.pit_id = parseInt(body.pit_id, 10);
      body.wet_tons = parseFloat(body.wet_tons);
      try {
        await API.post("/api/ledgers", body);
        flash("采掘单已入账", "ok");
        renderCut();
      } catch (e) {
        flash(e.message, "err");
      }
    };
  }

  async function renderDry() {
    const racks = await API.get("/api/racks");
    const ledgers = await API.get("/api/ledgers");
    const elig = ledgers.filter((l) => l.cleared && l.status !== "晾晒中");
    main.innerHTML = `
      <div class="card">
        <h2>开晾晒架次</h2>
        <form class="inline" id="form-rack">
          <label>架号<input name="rack_code" required /></label>
          <label>模式<select name="drying_mode">
            <option>露天条架</option><option>棚内翻晒</option><option>热风辅助</option>
          </select></label>
          <label>挂接采掘单<select name="ledger_id">${elig.map((l) => `<option value="${l.id}">${l.ledger_code}</option>`).join("")}</select></label>
          <label>备注<input name="note" /></label>
          <button type="submit">开架</button>
        </form>
      </div>
      <div class="card">
        <h2>含水采集</h2>
        <form class="inline" id="form-moist">
          <label>架次<select name="rack_id">${racks.filter((r) => !r.closed).map((r) => `<option value="${r.id}">${r.rack_code}</option>`).join("")}</select></label>
          <label>手工含水%<input name="moisture_pct" type="number" step="0.1" /></label>
          <label><input name="use_stub" type="checkbox" /> 用快测仪空桩</label>
          <button type="submit">记含水</button>
        </form>
      </div>
      <div class="card">
        <h2>晾晒架一览</h2>
        ${tableFrom(racks, [
          { key: "rack_code", label: "架号" },
          { key: "drying_mode", label: "模式" },
          { key: "target_moisture", label: "目标%" },
          {
            key: "closed",
            label: "收杆",
            fmt: (r) => (r.closed ? `已收 ${r.avg_moisture?.toFixed?.(1) ?? r.avg_moisture}%` : "进行中"),
          },
        ])}
        <div id="rack-close"></div>
      </div>`;
    const rc = document.getElementById("rack-close");
    racks
      .filter((r) => !r.closed)
      .forEach((r) => {
        const b = el("button", "", `收杆 ${r.rack_code}`);
        b.onclick = async () => {
          try {
            await API.post(`/api/racks/${r.id}/close`, {});
            flash("架次已收杆", "ok");
            renderDry();
          } catch (e) {
            flash(e.message, "err");
          }
        };
        rc.appendChild(b);
      });
    document.getElementById("form-rack").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      const lid = parseInt(fd.get("ledger_id"), 10);
      try {
        await API.post("/api/racks", {
          rack_code: fd.get("rack_code"),
          drying_mode: fd.get("drying_mode"),
          ledger_ids: [lid],
          note: fd.get("note") || "",
        });
        flash("晾晒架已开启", "ok");
        renderDry();
      } catch (e) {
        flash(e.message, "err");
      }
    };
    document.getElementById("form-moist").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/dry-readings", {
          rack_id: parseInt(fd.get("rack_id"), 10),
          moisture_pct: fd.get("moisture_pct") ? parseFloat(fd.get("moisture_pct")) : null,
          use_stub: fd.get("use_stub") === "on",
        });
        flash("含水已采集", "ok");
        renderDry();
      } catch (e) {
        flash(e.message, "err");
      }
    };
  }

  async function renderPress() {
    const machines = await API.get("/api/machines");
    const racks = (await API.get("/api/racks")).filter((r) => r.closed);
    const shifts = await API.get("/api/shifts");
    main.innerHTML = `
      <div class="card">
        <h2>开压砖机次</h2>
        <form class="inline" id="form-shift">
          <label>机次号<input name="shift_code" required /></label>
          <label>机台<select name="machine_id">${machines.map((m) => `<option value="${m.id}">${m.machine_code}</option>`).join("")}</select></label>
          <label>晾晒架<select name="rack_id">${racks.map((r) => `<option value="${r.id}">${r.rack_code}</option>`).join("")}</select></label>
          <label>计划砖数<input name="brick_plan" type="number" value="300" /></label>
          <button type="submit">开机次</button>
        </form>
      </div>
      <div class="card">
        <h2>结批</h2>
        <p class="muted">须先录入实际砖数，再点结批。未结批禁止正式热值证。</p>
        <div id="shift-ops"></div>
      </div>
      <div class="card">
        <h2>机次列表</h2>
        ${tableFrom(shifts, [
          { key: "shift_code", label: "机次" },
          { key: "machine_code", label: "机台" },
          { key: "brick_count", label: "砖数" },
          { key: "feed_tons", label: "投料干吨" },
          {
            key: "batched",
            label: "结批",
            fmt: (r) => (r.batched ? `<span class="badge ok">${r.batch_token}</span>` : "进行中"),
          },
        ])}
      </div>`;
    const ops = document.getElementById("shift-ops");
    shifts
      .filter((s) => !s.batched)
      .forEach((s) => {
        const wrap = el("div", "inline");
        const inp = el("input");
        inp.type = "number";
        inp.value = s.brick_count || s.brick_plan || 100;
        const b1 = el("button", "", "记砖数");
        b1.onclick = async () => {
          try {
            await API.patch(`/api/shifts/${s.id}/bricks`, { brick_count: parseInt(inp.value, 10) });
            flash("砖数已更新", "ok");
            renderPress();
          } catch (e) {
            flash(e.message, "err");
          }
        };
        const b2 = el("button", "secondary", "结批");
        b2.onclick = async () => {
          try {
            await API.post(`/api/shifts/${s.id}/batch`, {});
            flash("机次已结批", "ok");
            renderPress();
          } catch (e) {
            flash(e.message, "err");
          }
        };
        wrap.append(`机次 ${s.shift_code} `, inp, b1, b2);
        ops.appendChild(wrap);
      });
    document.getElementById("form-shift").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/shifts", {
          shift_code: fd.get("shift_code"),
          machine_id: parseInt(fd.get("machine_id"), 10),
          rack_ids: [parseInt(fd.get("rack_id"), 10)],
          brick_plan: parseInt(fd.get("brick_plan"), 10) || 0,
          note: "",
        });
        flash("机次已开启", "ok");
        renderPress();
      } catch (e) {
        flash(e.message, "err");
      }
    };
  }

  async function renderCalorific() {
    const shifts = await API.get("/api/shifts");
    const certs = await API.get("/api/certs");
    const heatBoard = await API.get("/api/heat/board").catch(() => null);
    const open = shifts.filter((s) => s.batched || true);
    main.innerHTML = `
      <div class="card heat-gate-card">
        <h2>热值检定 → 送检回执 → 发运合格章</h2>
        <p class="muted">正式热值证是出证环节；发运合格章另有送检闸门（peatbriq-02 路径一）：
          样袋须先在<a class="btn-link" href="/heat.html">热值送检页</a>登记送检、回执到齐，
          发运页才允许盖「送检合格章锁」保护的正式合格章。
          ${heatBoard ? `当前送检样袋 ${heatBoard.submission_count} · 待回执 ${heatBoard.awaiting_receipt_count} · 台账齐套 ${heatBoard.complete_batch_count} · 已盖合格章 ${heatBoard.stamped_count}` : ""}
        </p>
      </div>
      <div class="card">
        <h2>热值采样</h2>
        <form class="inline" id="form-sample">
          <label>机次<select name="shift_id">${open.map((s) => `<option value="${s.id}">${s.shift_code}</option>`).join("")}</select></label>
          <label>绑水%<input name="moisture_pct" type="number" step="0.1" value="22" required /></label>
          <label>手工 MJ/kg<input name="mj_per_kg" type="number" step="0.01" /></label>
          <label><input name="use_stub" type="checkbox" checked /> 热量计空桩</label>
          <button type="submit">记样</button>
        </form>
      </div>
      <div class="card">
        <h2>出热值证</h2>
        <form class="inline" id="form-cert">
          <label>证号<input name="cert_code" required /></label>
          <label>机次<select name="shift_id">${shifts.map((s) => `<option value="${s.id}">${s.shift_code}</option>`).join("")}</select></label>
          <label><input name="as_shadow" type="checkbox" /> 影子证</label>
          <button type="submit">出证</button>
        </form>
        <p class="muted">正式证须机次已结批。影子证不能垛入库或发运。</p>
      </div>
      <div class="card">
        <h2>热值证列表</h2>
        ${tableFrom(certs, [
          { key: "cert_code", label: "证号" },
          { key: "shift_code", label: "机次" },
          { key: "grade", label: "档位" },
          { key: "mj_per_kg", label: "MJ/kg" },
          { key: "status", label: "状态" },
        ])}
      </div>`;
    document.getElementById("form-sample").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/cal-samples", {
          shift_id: parseInt(fd.get("shift_id"), 10),
          moisture_pct: parseFloat(fd.get("moisture_pct")),
          mj_per_kg: fd.get("mj_per_kg") ? parseFloat(fd.get("mj_per_kg")) : null,
          use_stub: fd.get("use_stub") === "on",
        });
        flash("热值样已记", "ok");
        renderCalorific();
      } catch (e) {
        flash(e.message, "err");
      }
    };
    document.getElementById("form-cert").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/certs", {
          cert_code: fd.get("cert_code"),
          shift_id: parseInt(fd.get("shift_id"), 10),
          as_shadow: fd.get("as_shadow") === "on",
        });
        flash("热值证已出", "ok");
        renderCalorific();
      } catch (e) {
        flash(e.message, "err");
      }
    };
  }

  async function renderStack() {
    const stacks = await API.get("/api/stacks");
    const certs = (await API.get("/api/certs")).filter((c) => !c.is_shadow && c.status === "正式");
    const intakes = await API.get("/api/intakes");
    main.innerHTML = `
      <div class="card">
        <h2>垛码入库</h2>
        <form class="inline" id="form-intake">
          <label>入库单<input name="intake_code" required /></label>
          <label>垛<select name="stack_id">${stacks.map((s) => `<option value="${s.id}">${s.stack_code}</option>`).join("")}</select></label>
          <label>热值证<select name="cert_id">${certs.map((c) => `<option value="${c.id}">${c.cert_code}</option>`).join("")}</select></label>
          <label>吨<input name="tons_in" type="number" step="0.1" required /></label>
          <button type="submit">入库</button>
        </form>
      </div>
      <div class="card">
        <h2>垛位</h2>
        ${tableFrom(stacks, [
          { key: "stack_code", label: "垛码" },
          { key: "yard_slot", label: "场位" },
          { key: "remain_tons", label: "余吨" },
          { key: "cap_tons", label: "容量" },
          { key: "status", label: "状态" },
        ])}
      </div>
      <div class="card">
        <h2>入库记录</h2>
        ${tableFrom(intakes, [
          { key: "intake_code", label: "单号" },
          { key: "stack_code", label: "垛" },
          { key: "cert_code", label: "热值证" },
          { key: "tons_in", label: "吨" },
          { key: "status", label: "状态" },
        ])}
      </div>`;
    document.getElementById("form-intake").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/intakes", {
          intake_code: fd.get("intake_code"),
          stack_id: parseInt(fd.get("stack_id"), 10),
          cert_id: parseInt(fd.get("cert_id"), 10),
          tons_in: parseFloat(fd.get("tons_in")),
          as_shadow: false,
        });
        flash("已垛入库", "ok");
        renderStack();
      } catch (e) {
        flash(e.message, "err");
      }
    };
  }

  async function renderShip() {
    const stacks = (await API.get("/api/stacks")).filter((s) => s.remain_tons > 0);
    const certs = (await API.get("/api/certs")).filter(
      (c) => !c.is_shadow && c.status === "正式" && (c.grade === "优燃" || c.grade === "合格")
    );
    const rows = await API.get("/api/dispatches");
    const berths = await API.get("/api/ref/berths");
    // pb_f02：发运页的「可盖/章栏」一律以服务端批次台账为准，不做客户端乐观判定
    const ledger = await API.get("/api/heat/ledger");
    const stamps = await API.get("/api/ship/stamps");
    const ledgerRows = ledger.rows || [];
    main.innerHTML = `
      <div class="card heat-stamp-card">
        <h2>发运合格章 · 热值送检闸门</h2>
        <p class="muted">主链路「热值样未送检禁写发运合格章」：未送检 / 回执未齐的批次不会被刷成可盖；
          盖章经锁面「送检合格章锁」与回执核验共事务落库，落败争用只记痕迹、章表唯一。</p>
        ${tableFrom(ledgerRows, [
          { key: "shift_code", label: "批次机次" },
          {
            key: "cert_code",
            label: "正式热值证",
            fmt: (r) =>
              r.cert_code
                ? `${r.cert_code} <span class="badge ${r.grade === "优燃" || r.grade === "合格" ? "ok" : "warn"}">${r.grade || ""}</span>`
                : "<span class='badge warn'>无证</span>",
          },
          { key: "receipts", label: "送检/回执", fmt: (r) => `${r.submission_count} 袋 / ${r.receipt_count} 回执` },
          {
            key: "package_complete",
            label: "台账齐套",
            fmt: (r) =>
              r.package_complete
                ? "<span class='badge ok'>齐套</span>"
                : "<span class='badge warn'>未齐套</span>",
          },
          {
            key: "stamp",
            label: "章栏",
            fmt: (r) =>
              r.stamp
                ? `<span class="badge ok">已盖 ${r.stamp.stamp_code}</span>`
                : "<span class='badge warn'>未盖</span>",
          },
          {
            key: "_stamp_op",
            label: "盖章操作",
            fmt: (r) =>
              r.stampable
                ? `<button type="button" class="secondary" data-ship-stamp="${r.shift_id}">盖合格章</button>`
                : r.stamp
                  ? "<span class='muted'>章已落</span>"
                  : `<span class="muted" title="${(r.missing || []).join("；")}">禁盖：${(r.missing || ["条件未齐"])[0]}</span>`,
          },
        ])}
        <h3>正式章表（ship_stamps）</h3>
        ${tableFrom(stamps, [
          { key: "stamp_code", label: "合格章号" },
          { key: "shift_code", label: "批次" },
          { key: "grade", label: "证档" },
          { key: "receipt_codes", label: "绑定回执" },
          { key: "lock_name", label: "锁面" },
          { key: "actor", label: "盖章工号" },
          { key: "created_at", label: "落章时间", fmt: (r) => (r.created_at || "").replace("T", " ").slice(0, 16) },
        ])}
      </div>
      <div class="card">
        <h2>发运扣垛</h2>
        <form class="inline" id="form-ship">
          <label>发运单<input name="dispatch_code" required /></label>
          <label>垛<select name="stack_id">${stacks.map((s) => `<option value="${s.id}">${s.stack_code} (${s.remain_tons}t)</option>`).join("")}</select></label>
          <label>热值证<select name="cert_id">${certs.map((c) => `<option value="${c.id}">${c.cert_code}</option>`).join("")}</select></label>
          <label>吨<input name="tons_out" type="number" step="0.1" required /></label>
          <label>泊位<select name="berth">${berths.map((b) => `<option>${b.berth}</option>`).join("")}</select></label>
          <button type="submit">扣垛发运</button>
        </form>
        <p class="muted">无合格正式热值证禁止扣吨；发运合格章状态见上方闸门面板（样袋未回执时章栏拒写）。</p>
      </div>
      <div class="card">
        <h2>发运记录</h2>
        ${tableFrom(rows, [
          { key: "dispatch_code", label: "单号" },
          { key: "stack_code", label: "垛" },
          { key: "tons_out", label: "吨" },
          { key: "berth", label: "泊位" },
          { key: "grade", label: "证档" },
        ])}
      </div>`;

    main.querySelectorAll("[data-ship-stamp]").forEach((btn) => {
      btn.onclick = async () => {
        const shiftId = parseInt(btn.getAttribute("data-ship-stamp"), 10);
        const stampCode = `ST-SHIP-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
        btn.disabled = true;
        try {
          await API.post("/api/ship/stamps", { stamp_code: stampCode, shift_id: shiftId });
          flash("发运合格章已落库（路径一 · 回执核验共事务）", "ok");
          renderShip();
        } catch (e) {
          btn.disabled = false;
          flash(e.message, "err");
        }
      };
    });

    document.getElementById("form-ship").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/dispatches", {
          dispatch_code: fd.get("dispatch_code"),
          stack_id: parseInt(fd.get("stack_id"), 10),
          cert_id: parseInt(fd.get("cert_id"), 10),
          tons_out: parseFloat(fd.get("tons_out")),
          berth: fd.get("berth"),
        });
        flash("发运已记账", "ok");
        renderShip();
      } catch (e) {
        flash(e.message, "err");
      }
    };
  }

  async function renderStubs() {
    const cal = await API.get("/api/stubs/calorimeter");
    const moist = await API.get("/api/stubs/moisture");
    const mutex = await API.get("/api/mutex");
    main.innerHTML = `
      <div class="grid">
        <div class="card">
          <h2>氧弹热量计空桩</h2>
          <p>联机：${cal.linked ? "是" : "否"} · 最近 ${cal.last_mj_kg ?? "—"} MJ/kg</p>
          <form class="inline" id="form-cal">
            <label><input name="linked" type="checkbox" ${cal.linked ? "checked" : ""}/> 联机</label>
            <label>MJ/kg<input name="last_mj_kg" type="number" step="0.01" value="${cal.last_mj_kg ?? 19}" /></label>
            <button type="submit">保存</button>
          </form>
        </div>
        <div class="card">
          <h2>含水快测仪空桩</h2>
          <p>联机：${moist.linked ? "是" : "否"} · 最近 ${moist.last_pct ?? "—"} %</p>
          <form class="inline" id="form-mst">
            <label><input name="linked" type="checkbox" ${moist.linked ? "checked" : ""}/> 联机</label>
            <label>含水%<input name="last_pct" type="number" step="0.1" value="${moist.last_pct ?? 25}" /></label>
            <button type="submit">保存</button>
          </form>
        </div>
      </div>
      <div class="card">
        <h2>互斥痕迹</h2>
        ${tableFrom(mutex.traces || [], [
          { key: "lock_name", label: "锁" },
          { key: "actor", label: "工号" },
          { key: "outcome", label: "结果" },
          { key: "created_at", label: "时间" },
        ])}
      </div>`;
    document.getElementById("form-cal").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      await API.patch("/api/stubs/calorimeter", {
        linked: fd.get("linked") === "on",
        last_mj_kg: parseFloat(fd.get("last_mj_kg")),
      });
      flash("热量计桩已更新", "ok");
      renderStubs();
    };
    document.getElementById("form-mst").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      await API.patch("/api/stubs/moisture", {
        linked: fd.get("linked") === "on",
        last_pct: parseFloat(fd.get("last_pct")),
      });
      flash("含水仪桩已更新", "ok");
      renderStubs();
    };
  }

  async function renderHeat() {
    const [shifts, submissions, receipts, ledger, board] = await Promise.all([
      API.get("/api/shifts"),
      API.get("/api/heat/submissions"),
      API.get("/api/heat/receipts"),
      API.get("/api/heat/ledger"),
      API.get("/api/heat/board"),
    ]);
    const rows = ledger.rows || [];
    main.innerHTML = `
      <div class="card heat-gate-card">
        <h2>热值样送检 · 样袋与回执</h2>
        <p class="muted">晨会切口 peatbriq-02：样袋未回而章先落是事故。本页是主链路起点（页序送检页起手）：
          先登记送检样袋，回执到齐后台账才判「齐套」，发运页/本页的正式合格章才允许落笔。</p>
        <div class="grid">
          <div class="card mini"><div class="stat">${board.submission_count ?? 0}</div><span class="muted">送检样袋</span></div>
          <div class="card mini"><div class="stat">${board.receipt_count ?? 0}</div><span class="muted">回执到齐</span></div>
          <div class="card mini"><div class="stat">${board.awaiting_receipt_count ?? 0}</div><span class="muted">待回执</span></div>
          <div class="card mini"><div class="stat">${board.complete_batch_count ?? 0}</div><span class="muted">台账齐套</span></div>
          <div class="card mini"><div class="stat">${board.stamped_count ?? 0}</div><span class="muted">已盖合格章</span></div>
        </div>
      </div>
      <div class="grid">
        <div class="card">
          <h2>登记送检样袋</h2>
          <form class="inline" id="form-heat-submit">
            <label>送检单号<input name="submission_code" required placeholder="SJ-2604-001" /></label>
            <label>样袋号<input name="bag_code" required placeholder="BAG-需氧-01" /></label>
            <label>批次机次<select name="shift_id">${shifts.map((s) => `<option value="${s.id}">${s.shift_code}</option>`).join("")}</select></label>
            <label>备注<input name="note" placeholder="在途/送检" /></label>
            <button type="submit">登记送检</button>
          </form>
          <p class="muted">登记即表示样袋已送出送检；此时尚无回执，批次不可盖章。</p>
        </div>
        <div class="card">
          <h2>登记送检回执</h2>
          <form class="inline" id="form-heat-receipt">
            <label>回执号<input name="receipt_code" required placeholder="HS-2604-001" /></label>
            <label>送检样袋<select name="submission_id">${submissions.map((s) => `<option value="${s.id}">${s.submission_code} · ${s.bag_code || "样袋"}${s.receipt_code ? `（已回执 ${s.receipt_code}）` : "（待回执）"}</option>`).join("")}</select></label>
            <label>实验室<input name="lab_name" placeholder="热值实验室" /></label>
            <button type="submit">登记回执</button>
          </form>
          <p class="muted">每只样袋一张回执；一个批次的全部样袋回执到齐，台账才判齐套。</p>
        </div>
      </div>
      <div class="card">
        <h2>批次台账 · 齐套核验（分模块验真）</h2>
        ${tableFrom(rows, [
          { key: "shift_code", label: "批次机次" },
          {
            key: "batched",
            label: "结批",
            fmt: (r) => (r.batched ? "<span class='badge ok'>已结批</span>" : "<span class='badge warn'>未结批</span>"),
          },
          {
            key: "cert_code",
            label: "正式合格证",
            fmt: (r) =>
              r.cert_code
                ? `${r.cert_code} <span class="badge ${r.grade === "优燃" || r.grade === "合格" ? "ok" : "warn"}">${r.grade || ""}</span>`
                : "<span class='badge warn'>无合格证</span>",
          },
          { key: "submission_count", label: "送检袋" },
          { key: "receipt_count", label: "回执" },
          {
            key: "package_complete",
            label: "台账齐套",
            fmt: (r) =>
              r.package_complete
                ? "<span class='badge ok'>齐套</span>"
                : "<span class='badge warn'>未齐套</span>",
          },
          {
            key: "stamp",
            label: "合格章栏",
            fmt: (r) =>
              r.stamp
                ? `<span class="badge ok">已盖 ${r.stamp.stamp_code}</span>`
                : "<span class='badge warn'>未盖</span>",
          },
          {
            key: "_stamp_op",
            label: "盖章",
            fmt: (r) =>
              r.stampable
                ? `<button type="button" class="secondary" data-heat-stamp="${r.shift_id}">盖合格章</button>`
                : r.stamp
                  ? "<span class='muted'>章已落</span>"
                  : `<span class="muted" title="${(r.missing || []).join("；")}">禁盖</span>`,
          },
        ])}
        <p class="muted">齐套口径：机次已结批 ＋ 正式合格热值证（优燃/合格）＋ 送检样袋齐全且回执到齐。
          任一缺失，正式章栏拒写；未送检批次在发运页同样不会被刷成可盖。</p>
      </div>
      <div class="card">
        <h2>送检样袋 / 回执记录</h2>
        ${tableFrom(submissions, [
          { key: "submission_code", label: "送检单号" },
          { key: "bag_code", label: "样袋号" },
          { key: "shift_code", label: "批次" },
          {
            key: "status",
            label: "回执状态",
            fmt: (r) =>
              r.receipt_code
                ? `<span class="badge ok">已回执 ${r.receipt_code}</span>`
                : "<span class='badge warn'>在途 · 待回执</span>",
          },
          { key: "lab_name", label: "实验室" },
          { key: "sent_at", label: "送出时间", fmt: (r) => (r.sent_at || "").replace("T", " ").slice(0, 16) },
        ])}
        <h3>回执流水</h3>
        ${tableFrom(receipts, [
          { key: "receipt_code", label: "回执号" },
          { key: "submission_code", label: "送检单" },
          { key: "shift_code", label: "批次" },
          { key: "lab_name", label: "实验室" },
          { key: "received_at", label: "回执时间", fmt: (r) => (r.received_at || "").replace("T", " ").slice(0, 16) },
          { key: "actor", label: "登记工号" },
        ])}
      </div>`;

    document.getElementById("form-heat-submit").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/heat/submissions", {
          submission_code: fd.get("submission_code"),
          shift_id: parseInt(fd.get("shift_id"), 10),
          bag_code: fd.get("bag_code") || "",
          note: fd.get("note") || "",
        });
        flash("送检样袋已登记（等待回执）", "ok");
        renderHeat();
      } catch (e) {
        flash(e.message, "err");
      }
    };
    document.getElementById("form-heat-receipt").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await API.post("/api/heat/receipts", {
          receipt_code: fd.get("receipt_code"),
          submission_id: parseInt(fd.get("submission_id"), 10),
          lab_name: fd.get("lab_name") || "",
        });
        flash("送检回执已登记，台账重新核验齐套", "ok");
        renderHeat();
      } catch (e) {
        flash(e.message, "err");
      }
    };
    main.querySelectorAll("[data-heat-stamp]").forEach((btn) => {
      btn.onclick = async () => {
        const shiftId = parseInt(btn.getAttribute("data-heat-stamp"), 10);
        const stampCode = `ST-HEAT-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
        btn.disabled = true;
        try {
          await API.post("/api/ship/stamps", { stamp_code: stampCode, shift_id: shiftId });
          flash("发运合格章已落库（路径一 · 回执核验共事务）", "ok");
          renderHeat();
        } catch (e) {
          btn.disabled = false;
          flash(e.message, "err");
        }
      };
    });
  }

  function bindNav() {
    /* 顶栏由 vue-shell.js 托管 */
  }

  const routes = {
    home: renderHome,
    heat: renderHeat,
    cut: renderCut,
    dry: renderDry,
    press: renderPress,
    calorific: renderCalorific,
    stack: renderStack,
    ship: renderShip,
    stubs: renderStubs,
  };

  async function boot() {
    if (PAGE !== "login") API.requireAuth();
    bindNav();
    const fn = routes[PAGE];
    if (fn && main) {
      try {
        await fn();
      } catch (e) {
        flash(e.message, "err");
      }
    }
  }

  if (PAGE === "login") {
    const form = document.getElementById("login-form");
    if (form) {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          const res = await API.login(fd.get("login_name"), fd.get("password"));
          localStorage.setItem("peatbriq_token", res.token);
          localStorage.setItem("peatbriq_user", JSON.stringify(res.user));
          window.location.href = "/index.html";
        } catch (e) {
          flash(e.message, "err");
        }
      };
    }
  } else {
    boot();
  }
})();