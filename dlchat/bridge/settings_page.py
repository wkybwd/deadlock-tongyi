"""通译浏览器配置工作台（http://localhost:8791/settings）。

## 设计定位（与游戏内 /tongyi 面板职责分离、共享同一数据源）

游戏内 `/tongyi` 面板定位为「对局内轻量快捷抽屉」（快速切开关、切显示/气泡风格、重译、看历史），
受限于 Source 2 Panorama 引擎（无密码框、无剪贴板粘贴、视野宝贵）。

本网页定位为「完整配置工作台」，读写同一份 `/api/v1/settings`（落盘至
`%APPDATA%\\deadlock-tongyi\\settings.json`，保存即热生效，无需重启游戏）：
  · 服务商与模型（DeepSeek 云端 / 本地 Ollama / 自定义 OpenAI 兼容端点与常用预设）
  · 密码型 API Key 输入（支持显隐切换、清空、`${ENV}` 环境变量占位）
  · 聊天开关、语言行为、气泡主题与字号（右侧所见即所得实时预览）
  · 多语双向试翻沙盒与底层诊断

页面完全自包含：零外部 CSS/JS/字体依赖（断网/离线环境秒开），视觉统一采用
Deadlock Occult Noir（墨曜暖金）设计体系。
"""

from __future__ import annotations

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>通译 · Deadlock 配置工作台</title>
<style>
  :root{
    --bg:#12100e;
    --bg2:#181512;
    --card:#1b1815;
    --surface:#24201c;
    --input:#110f0d;
    --line:rgba(240,230,214,.11);
    --line-brass:rgba(214,180,114,.28);
    --text:#f2eadc;
    --dim:#a89f92;
    --brass:#d6b472;
    --brass-hi:#e6c88c;
    --jade:#5ac8a8;
    --warn:#e5ae63;
    --bad:#e06c5c;
  }
  *{box-sizing:border-box}
  body{
    margin:0;
    min-height:100vh;
    color:var(--text);
    background:
      radial-gradient(ellipse at 12% 0%, rgba(214,180,114,.09), transparent 46%),
      radial-gradient(ellipse at 88% 100%, rgba(90,200,168,.07), transparent 48%),
      var(--bg);
    font:14px/1.55 "Noto Sans SC","HarmonyOS Sans SC","Microsoft YaHei UI","Segoe UI",system-ui,sans-serif;
    padding:20px 18px 44px;
  }
  code, .mono{font-family:Consolas,"Cascadia Mono","JetBrains Mono",monospace}
  .wrap{max-width:1120px;margin:0 auto}

  /* Top Bar */
  .topbar{
    display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:14px;
    padding:16px 20px;margin-bottom:18px;
    background:var(--bg2);border:1px solid var(--line-brass);border-radius:14px;
  }
  .brand{display:flex;align-items:center;gap:12px}
  .emblem{
    width:38px;height:38px;border-radius:10px;flex-shrink:0;
    background:linear-gradient(135deg,#dfc082,#987336);color:#14110e;
    display:flex;align-items:center;justify-content:center;font-weight:700;font-size:17px;
    box-shadow:0 4px 14px rgba(214,180,114,.22);
  }
  .brand h1{margin:0;font-size:17px;font-weight:600;letter-spacing:.3px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  .brand .sub{font-size:12.5px;color:var(--dim);margin-top:2px}
  .pill{
    display:inline-flex;align-items:center;gap:6px;padding:2px 10px;border-radius:999px;
    font-size:12px;border:1px solid var(--line);color:var(--dim);background:var(--input);
  }
  .pill.ok{color:var(--jade);border-color:rgba(90,200,168,.42);background:rgba(90,200,168,.10)}
  .pill.warn{color:var(--warn);border-color:rgba(229,174,99,.45);background:rgba(229,174,99,.10)}
  .pill.bad{color:var(--bad);border-color:rgba(224,108,92,.45);background:rgba(224,108,92,.10)}
  .metrics{display:flex;align-items:center;gap:14px;flex-wrap:wrap;font-size:12.5px;color:var(--dim)}
  .metrics strong{color:var(--text);font-weight:600;font-variant-numeric:tabular-nums}

  /* Grid */
  .grid{display:grid;grid-template-columns:minmax(0,1.28fr) minmax(0,.92fr);gap:18px;align-items:start}
  @media (max-width:920px){.grid{grid-template-columns:1fr}}
  .col{display:flex;flex-direction:column;gap:16px;min-width:0}

  /* Card */
  .card{
    background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;
  }
  .card.primary{border-color:var(--line-brass)}
  .card-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:14px}
  .card-title{font-size:15px;font-weight:600;letter-spacing:.2px;display:flex;align-items:center;gap:8px}
  .card-hint{font-size:12px;color:var(--dim)}

  /* Provider selector */
  .prov-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:14px}
  @media (max-width:560px){.prov-grid{grid-template-columns:1fr}}
  .prov-btn{
    text-align:left;padding:10px 12px;border-radius:10px;cursor:pointer;
    background:var(--surface);border:1px solid var(--line);color:var(--text);transition:.15s;
  }
  .prov-btn:hover{border-color:var(--line-brass)}
  .prov-btn.active{background:rgba(214,180,114,.14);border-color:var(--brass)}
  .prov-btn .pname{font-size:13px;font-weight:600}
  .prov-btn .pdesc{font-size:11.5px;color:var(--dim);margin-top:2px}

  /* Presets bar */
  .presets{display:flex;flex-wrap:wrap;gap:6px;margin:-4px 0 14px}
  .preset-chip{
    padding:4px 10px;border-radius:999px;font-size:12px;cursor:pointer;
    background:var(--surface);border:1px solid var(--line);color:#dfd4c3;transition:.15s;
  }
  .preset-chip:hover{border-color:var(--brass);color:var(--brass-hi)}

  /* Form controls */
  .row2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
  @media (max-width:560px){.row2{grid-template-columns:1fr}}
  .field{margin-bottom:12px}
  .field:last-child{margin-bottom:0}
  .label-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px}
  label{font-size:12.5px;color:var(--dim)}
  input[type=text],input[type=password],select,textarea{
    width:100%;background:var(--input);color:var(--text);
    border:1px solid var(--line);border-radius:9px;padding:9px 11px;font:inherit;font-size:13px;
    outline:none;transition:border-color .15s;
  }
  input:focus,select:focus,textarea:focus{border-color:var(--brass)}
  .inline-group{display:flex;gap:8px;align-items:center}
  .inline-group input{flex:1;min-width:0}

  button{
    background:var(--surface);color:var(--text);border:1px solid var(--line);
    border-radius:9px;padding:8px 14px;font:inherit;font-size:13px;cursor:pointer;transition:.15s;
    white-space:nowrap;
  }
  button:hover{border-color:var(--brass)}
  button.primary{
    background:var(--brass);border-color:var(--brass);color:#14110e;font-weight:600;
  }
  button.primary:hover{background:var(--brass-hi);border-color:var(--brass-hi)}
  button.primary.dirty{box-shadow:0 0 0 3px rgba(214,180,114,.25)}
  button.ghost{background:transparent;border-color:var(--line);color:var(--dim)}
  button.ghost:hover{color:var(--text);border-color:var(--line-brass)}
  button.danger{color:#f0a398;border-color:rgba(224,108,92,.35)}
  button.danger:hover{border-color:var(--bad);background:rgba(224,108,92,.12)}
  button.sm{padding:6px 10px;font-size:12px;border-radius:7px}

  .help{font-size:12px;color:var(--dim);margin-top:7px;line-height:1.55}
  .help code{background:var(--input);border:1px solid var(--line);border-radius:5px;padding:1px 5px;font-size:11.5px;color:#e4d6be}

  /* Toggle Switches */
  .toggle-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:14px}
  @media (max-width:560px){.toggle-grid{grid-template-columns:1fr}}
  .tcard{
    display:flex;align-items:center;justify-content:space-between;gap:10px;
    padding:10px 12px;border-radius:10px;background:var(--surface);border:1px solid var(--line);
    cursor:pointer;user-select:none;transition:.15s;
  }
  .tcard:hover{border-color:var(--line-brass)}
  .tcard.on{border-color:rgba(90,200,168,.38);background:rgba(90,200,168,.07)}
  .tcard .ttitle{font-size:13px;font-weight:500}
  .tcard .tsub{font-size:11.5px;color:var(--dim);margin-top:1px}
  .switch{
    width:38px;height:21px;border-radius:999px;background:#3a352f;position:relative;flex-shrink:0;transition:.15s;
  }
  .switch::after{
    content:"";position:absolute;top:2.5px;left:3px;width:16px;height:16px;border-radius:50%;
    background:#d6cdc0;transition:.15s;
  }
  .tcard.on .switch{background:var(--jade)}
  .tcard.on .switch::after{left:19px;background:#0e1d18}

  /* Bubble Theme Swatches */
  .swatch-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:12px}
  @media (max-width:560px){.swatch-grid{grid-template-columns:1fr}}
  .swatch{
    padding:10px 11px;border-radius:10px;background:var(--surface);border:1px solid var(--line);
    text-align:left;cursor:pointer;transition:.15s;
  }
  .swatch:hover{border-color:var(--line-brass)}
  .swatch.active{border-color:var(--brass);background:rgba(214,180,114,.12)}
  .swatch-bar{height:6px;border-radius:4px;margin-bottom:7px}
  .swatch .sname{font-size:12.5px;font-weight:600;color:var(--text)}
  .swatch .sdesc{font-size:11.5px;color:var(--dim);margin-top:1px}

  .seg{display:inline-flex;background:var(--input);border:1px solid var(--line);border-radius:9px;padding:3px;gap:3px}
  .seg button{border:0;background:transparent;padding:5px 12px;border-radius:6px;font-size:12.5px;color:var(--dim)}
  .seg button.active{background:var(--brass);color:#14110e;font-weight:600}

  /* Save Footer Bar */
  .action-bar{
    display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
    padding:14px 18px;background:var(--bg2);border:1px solid var(--line-brass);border-radius:12px;
  }
  .action-note{font-size:12.5px;color:var(--dim)}
  .action-note.dirty{color:var(--brass-hi)}

  /* Right Column: Live Deadlock HUD Preview */
  .hud-stage{
    border-radius:12px;padding:15px;border:1px solid rgba(240,230,214,.10);
    background:
      radial-gradient(ellipse at 20% 15%, rgba(214,180,114,.16), transparent 55%),
      radial-gradient(ellipse at 85% 85%, rgba(90,200,168,.12), transparent 55%),
      linear-gradient(155deg,#1d1a17 0%,#12100e 52%,#181513 100%);
  }
  .hud-label{font-size:11px;letter-spacing:1.2px;color:rgba(240,230,214,.52);margin-bottom:10px;display:flex;justify-content:space-between;align-items:center}
  .hud-row{display:flex;align-items:center;gap:8px}
  .hero-ico{
    width:32px;height:32px;border-radius:6px;flex-shrink:0;
    background:linear-gradient(135deg,#3d3328,#1e1915);border:1px solid rgba(214,180,114,.45);
    color:#d6b472;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:600;
  }
  .native-bubble{
    background:linear-gradient(180deg,#f3ebe0,#e6dac5);color:#161412;
    padding:5px 10px;border-radius:5px;font-size:13px;font-weight:500;
    box-shadow:0 3px 10px rgba(0,0,0,.45);
  }
  .trans-pill{
    display:inline-block;margin:5px 0 0 40px;max-width:260px;line-height:1.4;
    transition:.15s;
  }
  .hud-sep{border-top:1px dashed rgba(240,230,214,.12);margin:14px 0 12px}
  .chat-row{display:flex;align-items:flex-start;gap:8px}
  .chat-who{font-size:11.5px;color:#c9bfb0;margin-bottom:2px}
  .chat-who span{color:#6ad4b6}
  .chat-bubble{
    background:#ece5d8;color:#1e1b18;padding:5px 9px;border-radius:4px;font-size:13px;font-weight:500;
  }

  /* Test Sandbox */
  .samples{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
  .test-box{
    background:var(--input);border:1px solid var(--line);border-radius:10px;padding:12px 13px;
    margin-top:10px;min-height:66px;font-size:12.5px;line-height:1.6;
  }
  .test-line{display:flex;justify-content:space-between;gap:10px;margin-bottom:4px}
  .test-dst{font-size:14px;font-weight:500;color:var(--text);margin:4px 0}
  .test-terms{font-size:11.5px;color:var(--brass);margin-top:6px;padding-top:6px;border-top:1px dashed var(--line)}

  /* Diagnostics */
  details{border:1px solid var(--line);border-radius:12px;background:var(--card);padding:12px 16px}
  summary{cursor:pointer;font-size:13px;font-weight:500;color:var(--dim);list-style:none;display:flex;justify-content:space-between;align-items:center}
  summary::-webkit-details-marker{display:none}
  .kv{display:flex;justify-content:space-between;gap:12px;padding:6px 0;border-bottom:1px dashed rgba(255,255,255,.06);font-size:12.5px}
  .kv:last-child{border-bottom:0}
  .kv span:first-child{color:var(--dim);flex-shrink:0}
  .kv span:last-child{text-align:right;word-break:break-all}

  .hidden{display:none !important}
  .dimmed{opacity:.48}

  #toast{
    position:fixed;left:50%;transform:translateX(-50%);bottom:24px;z-index:99;
    background:#1f1b17;color:var(--text);border:1px solid var(--brass);
    border-radius:10px;padding:10px 18px;font-size:13px;opacity:0;
    box-shadow:0 12px 30px rgba(0,0,0,.55);transition:opacity .2s;pointer-events:none;
  }
  #toast.show{opacity:1}
</style>
</head>
<body>
<div class="wrap">
  <!-- Top Bar -->
  <header class="topbar">
    <div class="brand">
      <div class="emblem">译</div>
      <div>
        <h1>
          <span>通译 · 配置工作台</span>
          <span id="bridge_pill" class="pill">● 连接中…</span>
        </h1>
        <div class="sub">修改保存后自动同步至游戏内 · 对局内可鼠标点击聊天框右侧「通译」按钮快捷开关或重译</div>
      </div>
    </div>
    <div class="metrics">
      <span>英→中 <strong id="m_latin">-</strong></span>
      <span>中→英 <strong id="m_latout">-</strong></span>
      <span>缓存命中 <strong id="m_cache">-</strong></span>
      <button id="btn_reload" class="sm ghost">刷新</button>
    </div>
  </header>

  <main class="grid">
    <!-- Left Column: Forms -->
    <div class="col">
      <!-- 1. Engine & Key -->
      <section class="card primary">
        <div class="card-head">
          <div class="card-title">1. 翻译引擎与密钥</div>
          <span class="card-hint">支持 DeepSeek / 本地 Ollama / 任意 OpenAI 兼容</span>
        </div>

        <div class="prov-grid">
          <button type="button" class="prov-btn" data-prov="deepseek">
            <div class="pname">DeepSeek 云端</div>
            <div class="pdesc">默认 · 低延迟不占显存</div>
          </button>
          <button type="button" class="prov-btn" data-prov="local">
            <div class="pname">本地 Ollama</div>
            <div class="pdesc">离线隐私 · 零调用费用</div>
          </button>
          <button type="button" class="prov-btn" data-prov="openai">
            <div class="pname">自定义 OpenAI 兼容</div>
            <div class="pdesc">通义千问 / OpenRouter 等</div>
          </button>
        </div>

        <div id="presets_bar" class="presets hidden"></div>

        <div class="row2">
          <div class="field">
            <div class="label-bar">
              <label for="base_url">API 端点 (Base URL)</label>
            </div>
            <input type="text" id="base_url" class="mono" spellcheck="false" autocomplete="off"
                   placeholder="https://api.deepseek.com/v1">
          </div>
          <div class="field">
            <div class="label-bar">
              <label for="model">翻译模型</label>
              <button type="button" id="btn_models" class="sm ghost">拉取列表</button>
            </div>
            <input type="text" id="model" list="model_list" class="mono" spellcheck="false"
                   autocomplete="off" placeholder="deepseek-flash">
            <datalist id="model_list"></datalist>
          </div>
        </div>

        <div id="key_section" class="field">
          <div class="label-bar">
            <label for="api_key">API Key（填一次永久生效，支持 <code>${DEEPSEEK_API_KEY}</code>）</label>
            <span id="s_key" class="pill">-</span>
          </div>
          <div class="inline-group">
            <input type="password" id="api_key" class="mono" spellcheck="false" autocomplete="off"
                   placeholder="sk-...">
            <button type="button" id="btn_eye" class="sm">显示</button>
            <button type="button" id="btn_clear_key" class="sm ghost">清空</button>
          </div>
          <div class="help" id="key_help">
            · DeepSeek 可在 <b>platform.deepseek.com</b> 创建密钥；本地 Ollama 无需填 Key。<br>
            · 密钥仅保存在本机 <code>settings.json</code>，明文不会回传浏览器。
          </div>
        </div>
      </section>

      <!-- 2. Behavior & Languages -->
      <section class="card">
        <div class="card-head">
          <div class="card-title">2. 聊天翻译行为</div>
          <span class="card-hint">接收支持 英 / 俄 / 日 / 韩 / 希 / 泰 → 简中</span>
        </div>

        <div class="toggle-grid">
          <div class="tcard" data-toggle="receive_enabled" id="t_receive">
            <div>
              <div class="ttitle">接收翻译（外语 → 简中）</div>
              <div class="tsub">自动识别英/俄/日/韩等气泡与聊天</div>
            </div>
            <div class="switch"></div>
          </div>
          <div class="tcard" data-toggle="send_enabled" id="t_send">
            <div>
              <div class="ttitle">发送翻译（中文 → 英文）</div>
              <div class="tsub">打中文按触发键自动转写进输入框</div>
            </div>
            <div class="switch"></div>
          </div>
          <div class="tcard" data-toggle="glossary" id="t_glossary">
            <div>
              <div class="ttitle">Deadlock 术语表保护</div>
              <div class="tsub">英雄名 / 物品名 / 黑话精准对齐</div>
            </div>
            <div class="switch"></div>
          </div>
          <div class="tcard" data-toggle="show_original_on_hover" id="t_hover">
            <div>
              <div class="ttitle">悬停查看原文</div>
              <div class="tsub">在「只显示中文」模式下悬停显原文</div>
            </div>
            <div class="switch"></div>
          </div>
        </div>

        <div class="row2">
          <div class="field">
            <div class="label-bar"><label for="display_mode">收到的译文显示</label></div>
            <select id="display_mode">
              <option value="bilingual">双语（译文 + 原文）</option>
              <option value="replace">只显示中文（替换原文）</option>
            </select>
          </div>
          <div class="field">
            <div class="label-bar"><label for="outgoing_mode">我发出去的消息</label></div>
            <select id="outgoing_mode">
              <option value="bilingual">中英都发（双语对照）</option>
              <option value="english_only">只发英文</option>
            </select>
          </div>
          <div class="field">
            <div class="label-bar"><label for="separator">中英之间的分隔符</label></div>
            <select id="separator">
              <option value="pipe">中文 | 英文（半角竖线）</option>
              <option value="full">中文 ｜ 英文（全角竖线）</option>
              <option value="dot">中文 · 英文（轻量圆点）</option>
              <option value="arrow">中文 › 英文（方向箭头）</option>
              <option value="space">中文  英文（两个空格）</option>
            </select>
          </div>
          <div class="field">
            <div class="label-bar"><label for="trigger">发送翻译触发键</label></div>
            <select id="trigger">
              <option value="double_space">连按两下空格（推荐）</option>
              <option value="triple_space">连按三下空格</option>
            </select>
          </div>
          <div class="field">
            <div class="label-bar"><label for="context_rounds">上下文消歧（收到的消息）</label></div>
            <select id="context_rounds">
              <option value="0">不带上文（每句独立，最省 Token）</option>
              <option value="1">带 1 轮上文（推荐）</option>
              <option value="2">带 2 轮上文</option>
            </select>
          </div>
          <div class="field" id="keep_alive_field">
            <div class="label-bar"><label for="keep_alive">本地模型常驻显存</label></div>
            <select id="keep_alive">
              <option value="5m">5 分钟</option>
              <option value="30m">30 分钟</option>
              <option value="60m">60 分钟（推荐）</option>
              <option value="-1">常驻不卸载</option>
            </select>
          </div>
        </div>
      </section>

      <!-- 3. Bubble & Font Appearance -->
      <section class="card">
        <div class="card-head">
          <div class="card-title">3. 气泡与字体样式</div>
          <span class="card-hint">保存后无需重打包 VPK，游戏内自动同步</span>
        </div>

        <div class="swatch-grid">
          <button type="button" class="swatch" data-btheme="noir">
            <div class="swatch-bar" style="background:linear-gradient(90deg,#d6b472 18%,#1b1815 18%)"></div>
            <div class="sname">墨曜暖金（推荐）</div>
            <div class="sdesc">深炭墨底 · 做旧黄铜左条</div>
          </button>
          <button type="button" class="swatch" data-btheme="soul">
            <div class="swatch-bar" style="background:linear-gradient(90deg,#5ac8a8 18%,#121a18 18%)"></div>
            <div class="sname">炭影魂绿</div>
            <div class="sdesc">暗石绿底 · 灵魂青绿左条</div>
          </button>
          <button type="button" class="swatch" data-btheme="parchment">
            <div class="swatch-bar" style="background:linear-gradient(90deg,#a8823c 18%,#e5dbc8 18%)"></div>
            <div class="sname">暖纸融合</div>
            <div class="sdesc">羊皮纸浅底 · 炭黑墨水字</div>
          </button>
        </div>

        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px">
          <label>头顶气泡译文字号</label>
          <div class="seg" id="size_seg">
            <button type="button" data-size="13">13px</button>
            <button type="button" data-size="14">14px</button>
            <button type="button" data-size="15">15px</button>
            <button type="button" data-size="16">16px</button>
          </div>
        </div>
      </section>

      <!-- Action Footer -->
      <div class="action-bar">
        <span id="dirty_note" class="action-note">当前配置已同步</span>
        <div class="inline-group">
          <button type="button" id="btn_reset" class="ghost danger">恢复默认</button>
          <button type="button" id="save" class="primary">保存并热生效</button>
        </div>
      </div>
    </div>

    <!-- Right Column: Live Preview & Sandbox -->
    <div class="col">
      <!-- Live HUD Preview -->
      <section class="card">
        <div class="card-head">
          <div class="card-title">游戏内效果实时预览</div>
          <div class="seg" id="preview_state_seg">
            <button type="button" data-pstate="normal" class="active">译文</button>
            <button type="button" data-pstate="pending">翻译中</button>
            <button type="button" data-pstate="failed">失败</button>
          </div>
        </div>

        <div class="hud-stage">
          <div class="hud-label">
            <span>HUD TOP BAR · 头顶气泡</span>
            <span id="preview_theme_tag">墨曜暖金 · 14px</span>
          </div>
          <div class="hud-row">
            <div class="hero-ico">H</div>
            <div class="native-bubble">he's low, dive mid boss now!</div>
          </div>
          <div id="preview_bubble" class="trans-pill">他残血，现在冲大怪！</div>

          <div class="hud-sep"></div>

          <div class="hud-label"><span>CHAT WINDOW · 聊天框双语</span></div>
          <div class="chat-row">
            <div class="hero-ico" style="width:26px;height:26px;font-size:11px">A</div>
            <div>
              <div class="chat-who"><span>[友方]</span> Abrams</div>
              <div id="preview_chat" class="chat-bubble">mid no, grab urn | 中路没人，去拿魂瓮</div>
            </div>
          </div>
        </div>
      </section>

      <!-- Bidirectional Test Sandbox -->
      <section class="card">
        <div class="card-head">
          <div class="card-title">多语双向试翻沙盒</div>
          <span id="glossary_badge" class="card-hint">术语库就绪</span>
        </div>

        <div class="samples">
          <button type="button" class="preset-chip sample-btn" data-text="he is low, dive him">英文黑话</button>
          <button type="button" class="preset-chip sample-btn" data-text="он лоу, дави его">俄语喊话</button>
          <button type="button" class="preset-chip sample-btn" data-text="ミッドいない、壺手伝って">日语喊话</button>
          <button type="button" class="preset-chip sample-btn" data-text="미드 비었음 항아리 도와줘">韩语喊话</button>
          <button type="button" class="preset-chip sample-btn" data-text="别送了，抱团打大怪">中文发送</button>
        </div>

        <div class="inline-group">
          <input type="text" id="test_input" value="he is low, dive him" placeholder="输入任意外语或中文短句…">
          <button type="button" id="test" class="primary">试翻一句</button>
        </div>

        <div class="test-box" id="s_test">
          <div style="color:var(--dim)">点击「试翻一句」验证 API Key、网络连通性与术语对齐效果</div>
        </div>
      </section>

      <!-- Diagnostics -->
      <details>
        <summary>
          <span>系统状态与底层诊断</span>
          <span id="diag_summary" style="font-size:12px;font-weight:400">-</span>
        </summary>
        <div style="margin-top:10px">
          <div class="kv"><span>当前来源</span><span id="s_provider">-</span></div>
          <div class="kv"><span>当前模型</span><span id="s_model" class="mono">-</span></div>
          <div class="kv"><span>发出去的格式</span><span id="s_format">-</span></div>
          <div class="kv"><span>本地显存状态</span><span id="s_vram">-</span></div>
          <div class="kv"><span>用户设置文件</span><span id="s_file" class="mono">-</span></div>
          <div class="kv"><span>默认配置文件</span><span id="s_cfg" class="mono">-</span></div>
        </div>
      </details>
    </div>
  </main>
</div>

<div id="toast"></div>

<script>
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var toastTimer = null;

  var SEP_TEXT = { pipe: " | ", full: " ｜ ", dot: " · ", arrow: " › ", space: "  " };
  var BUBBLE_STYLES = {
    noir: {
      name: "墨曜暖金",
      normal:  { bg:"rgba(20,18,16,0.91)", fg:"#f3ebdc", bd:"1px solid rgba(214,180,114,0.28)", bl:"3px solid #d6b472", r:"2px 6px 6px 6px", sh:"0 1px 1px rgba(0,0,0,.75)" },
      pending: { bg:"rgba(20,18,16,0.72)", fg:"#bfb5a4", bd:"1px solid rgba(214,180,114,0.18)", bl:"3px solid rgba(214,180,114,0.45)", r:"2px 6px 6px 6px", sh:"none" },
      failed:  { bg:"rgba(44,21,18,0.92)", fg:"#f5bfb2", bd:"1px solid rgba(224,108,92,0.35)", bl:"3px solid #e06c5c", r:"2px 6px 6px 6px", sh:"0 1px 1px rgba(0,0,0,.7)" }
    },
    soul: {
      name: "炭影魂绿",
      normal:  { bg:"rgba(16,22,20,0.90)", fg:"#eaf4f0", bd:"1px solid rgba(90,200,168,0.28)", bl:"3px solid #5ac8a8", r:"2px 6px 6px 6px", sh:"0 1px 1px rgba(0,0,0,.75)" },
      pending: { bg:"rgba(16,22,20,0.70)", fg:"#a4c2b8", bd:"1px solid rgba(90,200,168,0.18)", bl:"3px solid rgba(90,200,168,0.45)", r:"2px 6px 6px 6px", sh:"none" },
      failed:  { bg:"rgba(44,21,18,0.92)", fg:"#f5bfb2", bd:"1px solid rgba(224,108,92,0.35)", bl:"3px solid #e06c5c", r:"2px 6px 6px 6px", sh:"0 1px 1px rgba(0,0,0,.7)" }
    },
    parchment: {
      name: "暖纸融合",
      normal:  { bg:"rgba(229,219,200,0.95)", fg:"#1a1714", bd:"1px solid rgba(90,74,48,0.28)", bl:"3px solid #a8823c", r:"2px 5px 5px 5px", sh:"none" },
      pending: { bg:"rgba(229,219,200,0.72)", fg:"#5e564a", bd:"1px solid rgba(90,74,48,0.18)", bl:"3px solid rgba(168,130,60,0.45)", r:"2px 5px 5px 5px", sh:"none" },
      failed:  { bg:"rgba(246,224,218,0.95)", fg:"#7a241b", bd:"1px solid rgba(186,72,58,0.35)", bl:"3px solid #c44a3b", r:"2px 5px 5px 5px", sh:"none" }
    }
  };

  var state = {
    provider: "deepseek",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-flash",
    receive_enabled: true,
    send_enabled: true,
    glossary: true,
    show_original_on_hover: true,
    display_mode: "bilingual",
    outgoing_mode: "bilingual",
    separator: "pipe",
    trigger: "double_space",
    context_rounds: 1,
    keep_alive: "60m",
    bubble_theme: "noir",
    bubble_font_size: 14,
    providersMeta: {},
    presets: [],
    previewState: "normal",
    clearKey: false,
    dirty: false
  };

  function toast(msg) {
    var el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove("show"); }, 2600);
  }

  function api(path, body) {
    var opts = body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { method: "GET" };
    return fetch(path, opts).then(function (r) { return r.json(); });
  }

  function escHtml(s) {
    return String(s || "").replace(/[&<>"]/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;" })[c];
    });
  }

  function markDirty(on) {
    state.dirty = !!on;
    $("dirty_note").textContent = state.dirty ? "有未保存的更改，点击右侧「保存并热生效」" : "当前配置已同步";
    $("dirty_note").className = "action-note" + (state.dirty ? " dirty" : "");
    $("save").classList.toggle("dirty", state.dirty);
  }

  function setModelDatalist(models) {
    var dl = $("model_list");
    dl.innerHTML = "";
    (models || []).forEach(function (m) {
      var opt = document.createElement("option");
      opt.value = m;
      dl.appendChild(opt);
    });
  }

  function renderPresets() {
    var bar = $("presets_bar");
    bar.innerHTML = "";
    if (state.provider !== "openai" || !state.presets.length) {
      bar.classList.add("hidden");
      return;
    }
    bar.classList.remove("hidden");
    state.presets.forEach(function (p) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "preset-chip";
      btn.textContent = p.label;
      btn.onclick = function () {
        state.base_url = p.base_url;
        $("base_url").value = p.base_url;
        if (p.models && p.models.length) {
          state.model = p.models[0];
          $("model").value = p.models[0];
          setModelDatalist(p.models);
        }
        markDirty(true);
        toast("已填充预设：" + p.label);
      };
      bar.appendChild(btn);
    });
  }

  function renderPreview() {
    var theme = BUBBLE_STYLES[state.bubble_theme] || BUBBLE_STYLES.noir;
    var st = theme[state.previewState] || theme.normal;
    var el = $("preview_bubble");
    el.style.backgroundColor = st.bg;
    el.style.color = st.fg;
    el.style.border = st.bd;
    el.style.borderLeft = st.bl;
    el.style.borderRadius = st.r;
    el.style.padding = "4px 10px";
    el.style.textShadow = st.sh;
    el.style.fontWeight = state.previewState === "pending" ? "400" : "500";
    el.style.fontSize = (state.previewState === "pending" ? Math.max(12, state.bubble_font_size - 1) : state.bubble_font_size) + "px";
    el.textContent = state.previewState === "pending" ? "···"
      : (state.previewState === "failed" ? "翻译失败" : "他残血，现在冲大怪！");
    $("preview_theme_tag").textContent = theme.name + " · " + state.bubble_font_size + "px";

    var chat = $("preview_chat");
    var sep = SEP_TEXT[state.separator] || " | ";
    chat.textContent = state.display_mode === "replace"
      ? "中路没人，去拿魂瓮"
      : ("mid no, grab urn" + sep + "中路没人，去拿魂瓮");
  }

  function renderControls() {
    document.querySelectorAll(".prov-btn").forEach(function (b) {
      b.classList.toggle("active", b.dataset.prov === state.provider);
    });
    $("base_url").value = state.base_url || "";
    $("model").value = state.model || "";
    $("key_section").classList.toggle("dimmed", state.provider === "local");
    $("keep_alive_field").classList.toggle("hidden", state.provider !== "local");

    ["receive_enabled", "send_enabled", "glossary", "show_original_on_hover"].forEach(function (k) {
      var card = document.querySelector('[data-toggle="' + k + '"]');
      if (card) card.classList.toggle("on", !!state[k]);
    });
    $("display_mode").value = state.display_mode;
    $("outgoing_mode").value = state.outgoing_mode;
    $("separator").value = state.separator;
    $("trigger").value = state.trigger;
    $("context_rounds").value = String(state.context_rounds);
    $("keep_alive").value = state.keep_alive;

    document.querySelectorAll(".swatch").forEach(function (b) {
      b.classList.toggle("active", b.dataset.btheme === state.bubble_theme);
    });
    document.querySelectorAll("#size_seg button").forEach(function (b) {
      b.classList.toggle("active", Number(b.dataset.size) === Number(state.bubble_font_size));
    });
    renderPresets();
    renderPreview();
  }

  function fill(data) {
    if (!data) return;
    $("bridge_pill").textContent = "● 翻译桥在线";
    $("bridge_pill").className = "pill ok";

    state.provider = data.provider || "deepseek";
    state.base_url = data.base_url || (data.resource && data.resource.baseUrl) || "";
    state.model = data.model || "";
    state.receive_enabled = data.receive_enabled !== false;
    state.send_enabled = data.send_enabled !== false;
    state.glossary = data.glossary !== false;
    state.show_original_on_hover = data.show_original_on_hover !== false;
    state.display_mode = data.display_mode || "bilingual";
    state.outgoing_mode = data.outgoing_mode || "bilingual";
    state.separator = data.separator || "pipe";
    state.trigger = data.trigger || "double_space";
    state.context_rounds = (data.context_rounds === 0 || data.context_rounds) ? Number(data.context_rounds) : 1;
    state.keep_alive = data.keep_alive || "60m";
    state.bubble_theme = data.bubble_theme || "noir";
    state.bubble_font_size = Number(data.bubble_font_size || 14);
    state.providersMeta = data.providers || {};
    state.presets = data.presets || [];
    state.clearKey = false;

    var masked = data.api_key || "";
    $("api_key").value = masked;
    $("api_key").dataset.masked = masked;

    var keyTag = $("s_key");
    var isLocal = state.provider === "local";
    keyTag.textContent = isLocal ? "本地不需要" : (data.keySet ? "已配置" : "未配置");
    keyTag.className = "pill " + (isLocal || data.keySet ? "ok" : "bad");

    setModelDatalist(data.models || ((state.providersMeta[state.provider] || {}).models) || []);

    var res = data.resource || {};
    var stats = res.stats || {};
    var lat = res.latencyMs || {};
    var reqs = stats.requests || 0;
    var hits = stats.cache_hits || 0;
    $("m_latin").textContent = lat["en->zh"] ? (lat["en->zh"] + " ms") : "-";
    $("m_latout").textContent = lat["zh->en"] ? (lat["zh->en"] + " ms") : "-";
    $("m_cache").textContent = reqs ? (Math.round(hits * 100 / reqs) + "% (" + hits + "/" + reqs + ")") : "0";

    var g = res.glossary || {};
    if (g.terms) {
      $("glossary_badge").textContent = "术语 " + g.terms + " · 短语 " + ((g.phrases || 0) + (g.phrasesZh || 0));
    }

    $("s_provider").textContent = (data.providerLabel || state.provider) + " (" + state.provider + ")";
    $("s_model").textContent = state.model || "-";
    var sepStr = SEP_TEXT[state.separator] || " | ";
    $("s_format").textContent = state.outgoing_mode === "bilingual"
      ? ("中英都发（中文" + sepStr + "英文）") : "只发英文";
    var be = data.backend || {};
    $("s_vram").textContent = isLocal
      ? (be.modelLoaded ? (be.processor || (be.vramPercent + "% GPU")) : (be.reachable === false ? "Ollama 未启动" : "尚未载入显存"))
      : "云端（不占本机显存）";
    $("s_file").textContent = res.settingsFile || "-";
    $("s_cfg").textContent = res.configFile || "-";
    $("diag_summary").textContent = (data.providerLabel || state.provider) + " · " + (state.model || "未选模型");

    renderControls();
    markDirty(false);
  }

  function reload() {
    return api("/api/v1/settings").then(fill).catch(function (e) {
      $("bridge_pill").textContent = "● 连不上桥";
      $("bridge_pill").className = "pill bad";
      toast("连不上翻译桥：" + e);
    });
  }

  function fetchModelsFor(prov) {
    api("/api/v1/models?d=" + encodeURIComponent(JSON.stringify({ provider: prov }))).then(function (r) {
      if (!r || !r.ok) return;
      var list = r.models || [];
      setModelDatalist(list);
      if (list.length && (!state.model || (prov !== "openai" && list.indexOf(state.model) === -1))) {
        state.model = list[0];
        $("model").value = list[0];
      }
      toast(list.length ? ("已拉取 " + list.length + " 个可用模型") : "当前来源无固定模型列表，可直接输入模型 ID");
    }).catch(function () {});
  }

  // Provider buttons
  document.querySelectorAll(".prov-btn").forEach(function (btn) {
    btn.onclick = function () {
      var next = btn.dataset.prov;
      if (next === state.provider) return;
      state.provider = next;
      var meta = state.providersMeta[next] || {};
      if (meta.base_url) state.base_url = meta.base_url;
      if (meta.models && meta.models.length) {
        state.model = meta.models[0];
        setModelDatalist(meta.models);
      } else if (next === "local") {
        fetchModelsFor("local");
      }
      renderControls();
      markDirty(true);
    };
  });

  // Toggles
  document.querySelectorAll(".tcard").forEach(function (card) {
    card.onclick = function () {
      var k = card.dataset.toggle;
      state[k] = !state[k];
      renderControls();
      markDirty(true);
    };
  });

  // Selects & text inputs
  ["display_mode", "outgoing_mode", "separator", "trigger", "keep_alive"].forEach(function (id) {
    $(id).onchange = function () {
      state[id] = this.value;
      renderPreview();
      markDirty(true);
    };
  });
  $("context_rounds").onchange = function () {
    state.context_rounds = Number(this.value);
    markDirty(true);
  };
  $("base_url").oninput = function () { state.base_url = this.value.trim(); markDirty(true); };
  $("model").oninput = function () { state.model = this.value.trim(); markDirty(true); };
  $("api_key").oninput = function () { state.clearKey = false; markDirty(true); };

  // Bubble theme & size
  document.querySelectorAll(".swatch").forEach(function (b) {
    b.onclick = function () {
      state.bubble_theme = b.dataset.btheme;
      renderControls();
      markDirty(true);
    };
  });
  document.querySelectorAll("#size_seg button").forEach(function (b) {
    b.onclick = function () {
      state.bubble_font_size = Number(b.dataset.size);
      renderControls();
      markDirty(true);
    };
  });
  document.querySelectorAll("#preview_state_seg button").forEach(function (b) {
    b.onclick = function () {
      state.previewState = b.dataset.pstate;
      document.querySelectorAll("#preview_state_seg button").forEach(function (x) {
        x.classList.toggle("active", x === b);
      });
      renderPreview();
    };
  });

  // Eye & clear key
  $("btn_eye").onclick = function () {
    var inp = $("api_key");
    var show = inp.type === "password";
    inp.type = show ? "text" : "password";
    this.textContent = show ? "隐藏" : "显示";
  };
  $("btn_clear_key").onclick = function () {
    $("api_key").value = "";
    $("api_key").dataset.masked = "";
    state.clearKey = true;
    markDirty(true);
    toast("已标记清空 API Key，点击「保存并热生效」生效");
  };
  $("btn_models").onclick = function () { fetchModelsFor(state.provider); };
  $("btn_reload").onclick = function () { reload().then(function () { toast("已刷新最新状态"); }); };

  // Save all settings
  $("save").onclick = function () {
    var payload = {
      provider: state.provider,
      base_url: $("base_url").value.trim(),
      model: $("model").value.trim(),
      receive_enabled: state.receive_enabled,
      send_enabled: state.send_enabled,
      glossary: state.glossary,
      show_original_on_hover: state.show_original_on_hover,
      display_mode: state.display_mode,
      outgoing_mode: state.outgoing_mode,
      separator: state.separator,
      trigger: state.trigger,
      context_rounds: state.context_rounds,
      keep_alive: state.keep_alive,
      bubble_theme: state.bubble_theme,
      bubble_font_size: state.bubble_font_size
    };
    var keyBox = $("api_key");
    var keyVal = keyBox.value.trim();
    if (state.clearKey && !keyVal) {
      payload.clear_api_key = true;
    } else if (keyVal && keyVal !== keyBox.dataset.masked) {
      payload.api_key = keyVal;
    }
    api("/api/v1/settings", payload).then(function (r) {
      if (!r || !r.ok) {
        toast("保存失败：" + ((r && r.error) || "未知错误"));
        return;
      }
      toast("已保存并热生效" + (r.modelReloaded ? "（模型客户端已重载）" : ""));
      reload();
    }).catch(function (e) { toast("保存失败：" + e); });
  };

  // Reset defaults
  var resetArmed = false;
  $("btn_reset").onclick = function () {
    if (!resetArmed) {
      resetArmed = true;
      this.textContent = "再次点击确认恢复";
      var btn = this;
      setTimeout(function () { resetArmed = false; btn.textContent = "恢复默认"; }, 3500);
      return;
    }
    resetArmed = false;
    this.textContent = "恢复默认";
    api("/api/v1/settings", { reset: true }).then(function (r) {
      if (r && r.ok) { toast("已恢复默认配置"); reload(); }
      else toast("恢复失败：" + ((r && r.error) || "未知错误"));
    }).catch(function (e) { toast("恢复失败：" + e); });
  };

  // Sandbox samples & test
  document.querySelectorAll(".sample-btn").forEach(function (b) {
    b.onclick = function () {
      $("test_input").value = b.dataset.text;
      $("test").click();
    };
  });

  $("test").onclick = function () {
    var text = $("test_input").value.trim() || "he is low, dive him";
    var box = $("s_test");
    box.innerHTML = '<div style="color:var(--dim)">翻译测试中…（首次调用可能需要 1–3 秒）</div>';
    api("/api/v1/settings/test", { text: text, source: "auto" }).then(function (r) {
      if (r && r.ok) {
        var dir = r.direction === "zh->en" ? "中文 → 英文" : ((r.detectedLanguage || "外语").toUpperCase() + " → 简中");
        var terms = (r.terms && r.terms.length)
          ? '<div class="test-terms">命中术语：' + escHtml(r.terms.join(" · ")) + "</div>" : "";
        var back = r.back
          ? '<div style="color:var(--dim);margin-top:6px;font-size:12px">反向校验：' + escHtml(r.back) + " (" + (r.backMs || "-") + " ms)</div>" : "";
        box.innerHTML =
          '<div class="test-line"><span style="color:var(--brass)">' + escHtml(dir) + '</span>'
          + '<span class="mono" style="color:var(--jade)">' + escHtml(r.ms) + ' ms</span></div>'
          + '<div class="test-dst">' + escHtml(r.translation) + "</div>"
          + back + terms;
      } else {
        box.innerHTML = '<div style="color:var(--bad)">失败：' + escHtml((r && r.error) || "未知错误") + "</div>"
          + (r && r.hint ? '<div style="color:var(--dim);margin-top:4px">' + escHtml(r.hint) + "</div>" : "");
      }
    }).catch(function (e) {
      box.innerHTML = '<div style="color:var(--bad)">请求异常：' + escHtml(e) + "</div>";
    });
  };

  reload();
})();
</script>
</body>
</html>
"""
