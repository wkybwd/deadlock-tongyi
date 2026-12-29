"""通译浏览器配置工作台（http://localhost:8791/settings）。

## 设计定位（唯一完整配置中心，游戏内零弹窗）

游戏内保持零弹窗、无额外按钮（仅留 8px 状态灯、自动淡出状态提示以及 `/ty off` / `/ty on`
免鼠标静音命令），避免 Source 2 Panorama 引擎无密码框、不能剪贴板粘贴、对局唤鼠标遮挡视野等问题。

本网页采用三栏桌面工作台架构（左侧分类导航 + 中间分类工作区 + 右侧常驻游戏内 HUD 实时预览），
划分为六大清晰分类：
  1. 模型与引擎：服务商切换（DeepSeek 云端 / 本地 Ollama）、下拉模型选择、端点与密钥管理
  2. 聊天与翻译：全语种对称收发开关、7 语种接收/发送目标语言、术语表保护、显示格式、分隔符芯片与触发键
  3. 外观与气泡：墨曜暖金 / 炭影魂绿 / 暖纸融合三套主题、13–16px 字号与三态效果对比
  4. 术语词库  ：游戏版本及英雄、装备、技能、黑话、短语分类检索与一键试翻
  5. 多语试翻  ：任意源语种 ↔ 7 种目标语言实时沙盒、反向校验、命中术语展示与会话试翻记录
  6. 状态与诊断：2.5 秒实时刷新遥测 KPI 仪表盘、配置文件路径复制、游戏内命令速查与重置维护

页面完全自包含：零外部 CSS/JS/字体依赖（断网/离线环境秒开），视觉统一采用
Deadlock Occult Noir（墨曜暖金）工业级设计体系。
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
    color-scheme:dark;
    --bg-0:#0e0d0b;
    --bg-1:#141210;
    --bg-2:#1a1714;
    --bg-3:#221e1a;
    --bg-hover:#29241f;
    --input:#0f0e0c;

    --border-subtle:rgba(244,234,218,.08);
    --border-default:rgba(244,234,218,.13);
    --border-strong:rgba(244,234,218,.22);
    --border-brass:rgba(214,180,114,.34);
    --highlight-top:inset 0 1px 0 rgba(255,244,224,.045);

    --text-primary:#f3ebdc;
    --text-secondary:#c4b9a8;
    --text-muted:#8f8578;

    --brass:#d6b472;
    --brass-hi:#e8cb8e;
    --brass-soft:rgba(214,180,114,.13);
    --jade:#5ac8a8;
    --jade-soft:rgba(90,200,168,.12);
    --warn:#e5ae63;
    --warn-soft:rgba(229,174,99,.13);
    --bad:#e06c5c;
    --bad-soft:rgba(224,108,92,.13);

    --radius-sm:6px;
    --radius-md:10px;
    --radius-lg:14px;
    --nav-w:236px;
    --dock-w:360px;
    --header-h:60px;

    --font-sans:"Noto Sans SC","HarmonyOS Sans SC","Microsoft YaHei UI","Segoe UI",system-ui,-apple-system,sans-serif;
    --font-mono:"Cascadia Mono","JetBrains Mono",Consolas,ui-monospace,monospace;
  }

  *{box-sizing:border-box}
  html,body{height:100%;margin:0;padding:0}
  body{
    color:var(--text-primary);
    background:
      radial-gradient(ellipse 60% 45% at 8% 0%, rgba(214,180,114,.07), transparent 65%),
      radial-gradient(ellipse 50% 45% at 96% 100%, rgba(90,200,168,.055), transparent 65%),
      var(--bg-0);
    font:13.5px/1.55 var(--font-sans);
    -webkit-font-smoothing:antialiased;
    overflow:hidden;
  }
  code,.mono{font-family:var(--font-mono)}
  button,input,select,textarea{font:inherit;color:inherit}

  /* Custom subtle scrollbars */
  ::-webkit-scrollbar{width:7px;height:7px}
  ::-webkit-scrollbar-track{background:transparent}
  ::-webkit-scrollbar-thumb{background:rgba(244,234,218,.12);border-radius:99px}
  ::-webkit-scrollbar-thumb:hover{background:rgba(214,180,114,.30)}

  /* ==================== App Shell ==================== */
  .app{
    display:grid;
    grid-template-columns:var(--nav-w) minmax(0,1fr) var(--dock-w);
    height:100vh;
    width:100vw;
    overflow:hidden;
  }

  /* Left Navigation Rail */
  .sidebar{
    background:var(--bg-1);
    border-right:1px solid var(--border-subtle);
    display:flex;
    flex-direction:column;
    min-height:0;
    user-select:none;
  }
  .brand-box{
    height:var(--header-h);
    padding:0 16px;
    display:flex;
    align-items:center;
    gap:11px;
    border-bottom:1px solid var(--border-subtle);
    flex-shrink:0;
  }
  .emblem{
    width:32px;height:32px;border-radius:9px;flex-shrink:0;
    background:linear-gradient(145deg,#e4c485 0%,#9e7838 100%);
    color:#14110e;
    display:flex;align-items:center;justify-content:center;
    font-weight:700;font-size:15px;letter-spacing:0;
    box-shadow:0 3px 12px rgba(214,180,114,.22), inset 0 1px 0 rgba(255,255,255,.35);
  }
  .brand-meta{min-width:0;flex:1}
  .brand-name{
    font-size:14.5px;font-weight:600;letter-spacing:.3px;
    display:flex;align-items:center;gap:6px;line-height:1.2;
  }
  .brand-ver{
    font-size:10px;font-family:var(--font-mono);font-weight:500;
    color:var(--brass);background:var(--brass-soft);
    border:1px solid rgba(214,180,114,.25);border-radius:4px;
    padding:1px 5px;
  }
  .brand-sub{font-size:11px;color:var(--text-muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

  /* Bridge Status Card inside Sidebar */
  .bridge-card{
    margin:12px 12px 6px;
    padding:10px 11px;
    border-radius:var(--radius-md);
    background:var(--bg-2);
    border:1px solid var(--border-subtle);
    box-shadow:var(--highlight-top);
    flex-shrink:0;
  }
  .bridge-top{display:flex;align-items:center;justify-content:space-between;gap:8px}
  .status-dot-wrap{display:flex;align-items:center;gap:7px;font-size:12px;font-weight:500}
  .sdot{width:8px;height:8px;border-radius:50%;background:var(--text-muted);flex-shrink:0;position:relative}
  .sdot.ok{background:var(--jade);box-shadow:0 0 8px rgba(90,200,168,.55)}
  .sdot.warn{background:var(--warn);box-shadow:0 0 8px rgba(229,174,99,.45)}
  .sdot.bad{background:var(--bad);box-shadow:0 0 8px rgba(224,108,92,.45)}
  .bridge-detail{
    margin-top:5px;font-size:11.5px;color:var(--text-muted);
    white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
    font-family:var(--font-mono);
  }
  .bridge-mod{
    margin-top:6px;padding-top:6px;border-top:1px dashed var(--border-subtle);
    font-size:11px;color:var(--text-muted);
    display:flex;align-items:center;justify-content:space-between;gap:6px;
    white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  }
  .bridge-mod.ok{color:var(--jade)}
  .bridge-mod.warn{color:var(--warn);font-weight:500}
  .mismatch-banner{
    margin:12px 26px 0;padding:10px 14px;border-radius:var(--radius-md);
    background:var(--warn-soft);border:1px solid rgba(229,174,99,.45);
    color:var(--warn);font-size:12.5px;line-height:1.5;
    display:flex;align-items:center;justify-content:space-between;gap:12px;
    flex-shrink:0;
  }
  .icon-btn{
    width:26px;height:26px;padding:0;border-radius:7px;
    display:inline-flex;align-items:center;justify-content:center;
    background:transparent;border:1px solid transparent;color:var(--text-muted);
    cursor:pointer;transition:.15s;flex-shrink:0;
  }
  .icon-btn:hover{background:var(--bg-3);border-color:var(--border-default);color:var(--text-primary)}
  .icon-btn svg{width:14px;height:14px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}

  /* Nav List */
  .nav-scroll{flex:1;overflow-y:auto;padding:8px 10px 12px}
  .nav-group{margin-bottom:14px}
  .nav-group:last-child{margin-bottom:0}
  .nav-label{
    font-size:10.5px;font-weight:600;letter-spacing:1.1px;text-transform:uppercase;
    color:var(--text-muted);padding:4px 10px 6px;
  }
  .nav-item{
    width:100%;display:flex;align-items:center;gap:10px;
    padding:8.5px 10px;margin-bottom:2px;border-radius:8px;
    border:1px solid transparent;background:transparent;color:var(--text-secondary);
    cursor:pointer;text-align:left;transition:background .14s, color .14s, border-color .14s;
    position:relative;
  }
  .nav-item svg{
    width:16px;height:16px;flex-shrink:0;stroke:currentColor;fill:none;
    stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round;opacity:.82;
  }
  .nav-item:hover{background:rgba(244,234,218,.045);color:var(--text-primary)}
  .nav-item.active{
    background:rgba(214,180,114,.11);
    border-color:rgba(214,180,114,.22);
    color:var(--text-primary);font-weight:500;
  }
  .nav-item.active svg{color:var(--brass);opacity:1}
  .nav-item.active::before{
    content:"";position:absolute;left:-1px;top:7px;bottom:7px;width:3px;
    border-radius:0 3px 3px 0;background:var(--brass);
  }
  .nav-text{flex:1;min-width:0;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .nav-badge{
    width:7px;height:7px;border-radius:50%;background:var(--bad);flex-shrink:0;
    box-shadow:0 0 6px rgba(224,108,92,.6);
  }
  .nav-kbd{
    font-family:var(--font-mono);font-size:10.5px;color:var(--text-muted);
    background:rgba(244,234,218,.05);border:1px solid var(--border-subtle);
    border-radius:4px;padding:0 5px;line-height:17px;flex-shrink:0;
  }
  .nav-item.active .nav-kbd{color:var(--brass);border-color:rgba(214,180,114,.25)}

  .sidebar-footer{
    padding:11px 14px;
    border-top:1px solid var(--border-subtle);
    background:rgba(14,13,11,.45);
    font-size:11.5px;color:var(--text-muted);
    flex-shrink:0;
  }
  .cmd-line{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-top:4px}
  .cmd-line code{
    font-size:11px;color:var(--brass);background:var(--bg-2);
    border:1px solid var(--border-subtle);border-radius:4px;padding:1px 6px;
  }

  /* ==================== Center Main Workspace ==================== */
  .main-pane{
    display:flex;flex-direction:column;min-width:0;min-height:0;
    background:transparent;
    position:relative;
  }
  .workspace-header{
    height:var(--header-h);
    padding:0 26px;
    display:flex;align-items:center;justify-content:space-between;gap:16px;
    border-bottom:1px solid var(--border-subtle);
    background:rgba(18,16,14,.82);
    backdrop-filter:blur(10px);
    flex-shrink:0;
  }
  .wh-left{min-width:0}
  .wh-title{font-size:15.5px;font-weight:600;letter-spacing:.2px;line-height:1.25}
  .wh-desc{font-size:12px;color:var(--text-muted);margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .wh-right{display:flex;align-items:center;gap:10px;flex-shrink:0}

  .metric-strip{
    display:flex;align-items:center;gap:9px;
    padding:4px 10px;border-radius:8px;
    background:var(--bg-2);border:1px solid var(--border-subtle);
    font-size:11.5px;color:var(--text-muted);
  }
  .metric-strip b{
    color:var(--text-primary);font-weight:600;
    font-family:var(--font-mono);font-variant-numeric:tabular-nums;margin-left:3px;
  }
  .metric-div{width:1px;height:11px;background:var(--border-subtle)}

  .content-scroll{
    flex:1;overflow-y:auto;padding:18px 26px 28px;min-height:0;
  }
  .tab-panel{display:none;max-width:780px;margin:0 auto;animation:fadeSlide .16s ease-out}
  .tab-panel.active{display:block}
  @keyframes fadeSlide{
    from{opacity:0;transform:translateY(4px)}
    to{opacity:1;transform:translateY(0)}
  }

  /* Section & Setting Cards */
  .section-block{margin-bottom:16px}
  .section-block:last-child{margin-bottom:0}
  .section-head{
    display:flex;align-items:baseline;justify-content:space-between;gap:12px;
    margin-bottom:9px;padding:0 2px;
  }
  .section-title{font-size:13.5px;font-weight:600;color:var(--text-primary);letter-spacing:.2px}
  .section-sub{font-size:12px;color:var(--text-muted)}

  .panel{
    background:var(--bg-2);
    border:1px solid var(--border-subtle);
    border-radius:var(--radius-lg);
    box-shadow:var(--highlight-top), 0 8px 24px rgba(0,0,0,.22);
    overflow:hidden;
  }
  .panel.brass-edge{border-color:var(--border-brass)}
  .panel-pad{padding:16px 18px}

  /* Industrial Setting Rows */
  .setting-row{
    display:flex;align-items:center;justify-content:space-between;gap:16px;
    padding:11.5px 18px;
    border-bottom:1px solid var(--border-subtle);
    transition:background .14s;
  }
  .setting-row:last-child{border-bottom:0}
  .setting-row.clickable{cursor:pointer;user-select:none}
  .setting-row.clickable:hover{background:rgba(244,234,218,.025)}
  .setting-row.stacked{flex-direction:column;align-items:stretch;gap:10px}
  .row-info{min-width:0;flex:1}
  .row-title{
    font-size:13.5px;font-weight:500;color:var(--text-primary);
    display:flex;align-items:center;gap:8px;flex-wrap:wrap;
  }
  .row-desc{font-size:12px;color:var(--text-muted);margin-top:2px;line-height:1.45}
  .row-ctrl{flex-shrink:0;display:flex;align-items:center;gap:8px}

  /* Pills & Badges */
  .pill{
    display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;
    font-size:11.5px;font-weight:500;border:1px solid var(--border-default);
    color:var(--text-secondary);background:var(--input);line-height:1.45;
  }
  .pill.ok{color:var(--jade);border-color:rgba(90,200,168,.38);background:var(--jade-soft)}
  .pill.warn{color:var(--warn);border-color:rgba(229,174,99,.42);background:var(--warn-soft)}
  .pill.bad{color:var(--bad);border-color:rgba(224,108,92,.42);background:var(--bad-soft)}
  .pill.brass{color:var(--brass-hi);border-color:rgba(214,180,114,.38);background:var(--brass-soft)}

  /* Provider Cards (2 clean columns: DeepSeek Cloud + Local Ollama) */
  .prov-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
  .prov-btn{
    position:relative;text-align:left;padding:13px 14px;border-radius:var(--radius-md);
    background:var(--bg-3);border:1px solid var(--border-subtle);color:var(--text-primary);
    cursor:pointer;transition:.16s;display:flex;flex-direction:column;gap:4px;
    box-shadow:var(--highlight-top);
  }
  .prov-btn:hover{border-color:var(--border-brass);background:var(--bg-hover)}
  .prov-btn.active{
    background:linear-gradient(160deg,rgba(214,180,114,.15),rgba(214,180,114,.05));
    border-color:var(--brass);
    box-shadow:0 0 0 1px rgba(214,180,114,.25), 0 6px 18px rgba(0,0,0,.28);
  }
  .prov-top{display:flex;align-items:center;justify-content:space-between;gap:8px}
  .prov-ico{
    width:28px;height:28px;border-radius:7px;display:flex;align-items:center;justify-content:center;
    background:rgba(244,234,218,.06);color:var(--text-secondary);
  }
  .prov-btn.active .prov-ico{background:rgba(214,180,114,.20);color:var(--brass-hi)}
  .prov-ico svg{width:15px;height:15px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
  .prov-tag{font-size:10.5px;color:var(--text-muted);padding:1px 6px;border-radius:4px;background:rgba(0,0,0,.26)}
  .prov-btn.active .prov-tag{color:var(--brass-hi);background:rgba(214,180,114,.16)}
  .prov-btn .pname{font-size:13.5px;font-weight:600;margin-top:4px}
  .prov-btn .pdesc{font-size:11.5px;color:var(--text-muted);line-height:1.4}

  /* Presets bar */
  .presets-wrap{
    margin-top:12px;padding:10px 12px;border-radius:var(--radius-md);
    background:rgba(15,14,12,.55);border:1px dashed var(--border-default);
  }
  .presets-label{font-size:11.5px;color:var(--text-muted);margin-bottom:7px}
  .presets{display:flex;flex-wrap:wrap;gap:6px}
  .chip{
    padding:5px 11px;border-radius:999px;font-size:12px;cursor:pointer;
    background:var(--bg-3);border:1px solid var(--border-subtle);color:var(--text-secondary);
    transition:.14s;display:inline-flex;align-items:center;gap:5px;
  }
  .chip:hover{border-color:var(--brass);color:var(--brass-hi);background:var(--bg-hover)}
  .chip.active{background:var(--brass-soft);border-color:var(--brass);color:var(--brass-hi);font-weight:500}
  .chip .lang-tag{
    font-family:var(--font-mono);font-size:10px;font-weight:600;
    color:var(--brass);opacity:.85;
  }

  /* Form Controls (Strictly Aligned!) */
  .field-grid{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.1fr);gap:14px;align-items:start}
  .field{display:flex;flex-direction:column;gap:6px;min-width:0}
  .field-label{
    display:flex;align-items:center;justify-content:space-between;gap:8px;
    min-height:22px;font-size:12.5px;font-weight:500;color:var(--text-secondary);
  }
  .field-label code{
    font-size:11px;color:var(--brass);background:var(--input);
    border:1px solid var(--border-subtle);border-radius:4px;padding:0 5px;
  }
  input[type=text],input[type=password],select,textarea{
    width:100%;height:38px;
    background:var(--input);color:var(--text-primary);
    border:1px solid var(--border-default);border-radius:9px;
    padding:0 12px;font-size:13px;outline:none;
    transition:border-color .15s, box-shadow .15s;
  }
  select{
    cursor:pointer;
    font-family:var(--font-sans);
    white-space:nowrap;
    overflow:hidden;
    text-overflow:ellipsis;
    padding:0 10px 0 12px;
  }
  select option{background:#161411;color:#f3ebdc}
  input[type=text]:focus,input[type=password]:focus,select:focus,textarea:focus{
    border-color:var(--brass);
    box-shadow:0 0 0 3px rgba(214,180,114,.14);
  }
  input[readonly]{color:var(--text-secondary);background:rgba(15,14,12,.55);cursor:default}
  input::placeholder{color:#675f55}

  .input-group{display:flex;align-items:center;gap:8px;width:100%}
  .input-group input,.input-group select{flex:1;min-width:0}

  .help-note{
    font-size:12px;color:var(--text-muted);line-height:1.55;margin-top:2px;
  }
  .help-note code{
    background:var(--input);border:1px solid var(--border-subtle);
    border-radius:4px;padding:1px 5px;font-size:11.5px;color:var(--text-secondary);
  }

  /* Buttons */
  .btn{
    height:34px;padding:0 13px;border-radius:8px;
    background:var(--bg-3);color:var(--text-primary);
    border:1px solid var(--border-default);
    font-size:12.5px;font-weight:500;cursor:pointer;
    display:inline-flex;align-items:center;justify-content:center;gap:6px;
    white-space:nowrap;transition:.15s;flex-shrink:0;
  }
  .btn svg{width:14px;height:14px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
  .btn:hover{border-color:var(--border-brass);background:var(--bg-hover)}
  .btn:active{transform:translateY(1px)}
  .btn.h38{height:38px}
  .btn.sm{height:28px;padding:0 10px;font-size:12px;border-radius:7px}
  .btn.primary{
    background:linear-gradient(180deg,#e0bf7e 0%,#c7a25c 100%);
    border-color:#d6b472;color:#14110e;font-weight:600;
    box-shadow:inset 0 1px 0 rgba(255,255,255,.32), 0 2px 10px rgba(214,180,114,.18);
  }
  .btn.primary:hover{background:linear-gradient(180deg,#ebd098 0%,#d3ae68 100%);border-color:var(--brass-hi)}
  .btn.primary.dirty{box-shadow:0 0 0 3px rgba(214,180,114,.28), 0 4px 16px rgba(214,180,114,.26)}
  .tab-panel[inert], .btn.primary:disabled{opacity:.6;pointer-events:none}
  .btn.ghost{background:transparent;border-color:var(--border-subtle);color:var(--text-secondary)}
  .btn.ghost:hover{color:var(--text-primary);border-color:var(--border-default);background:rgba(244,234,218,.04)}
  .btn.danger{color:#f2a89d;background:rgba(224,108,92,.08);border-color:rgba(224,108,92,.32)}
  .btn.danger:hover{background:rgba(224,108,92,.18);border-color:var(--bad);color:#ffd2cb}
  .btn-kbd{
    font-family:var(--font-mono);font-size:10.5px;opacity:.7;
    padding:1px 4px;border-radius:4px;background:rgba(20,17,14,.18);
  }

  /* Toggle Switch (Industrial Crisp) */
  .switch{
    width:40px;height:22px;border-radius:999px;flex-shrink:0;
    background:#332e28;border:1px solid rgba(244,234,218,.12);
    position:relative;transition:.16s;
  }
  .switch::after{
    content:"";position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;
    background:#bfb5a6;transition:.16s;box-shadow:0 1px 3px rgba(0,0,0,.45);
  }
  .setting-row.on .switch{background:var(--jade);border-color:rgba(90,200,168,.55)}
  .setting-row.on .switch::after{left:20px;background:#0d1f19}

  /* Segmented Control */
  .seg{
    display:inline-flex;align-items:center;
    background:var(--input);border:1px solid var(--border-default);
    border-radius:9px;padding:3px;gap:2px;
  }
  .seg button{
    border:0;background:transparent;color:var(--text-muted);
    padding:5px 11px;border-radius:6px;font-size:12px;font-weight:500;
    cursor:pointer;transition:.14s;white-space:nowrap;
  }
  .seg button:hover{color:var(--text-primary)}
  .seg button.active{
    background:var(--bg-3);color:var(--brass-hi);
    box-shadow:0 1px 4px rgba(0,0,0,.35), inset 0 1px 0 rgba(255,244,224,.06);
  }
  .seg.brass-fill button.active{background:var(--brass);color:#14110e;font-weight:600;box-shadow:none}
  .seg.lang-seg button{padding:5px 8.5px;font-size:11.5px}

  /* Separator Visual Chips (4 balanced options, all with spaces on both sides) */
  .sep-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px}
  .sep-btn{
    padding:10px 8px;border-radius:9px;background:var(--input);
    border:1px solid var(--border-subtle);color:var(--text-secondary);
    cursor:pointer;text-align:center;transition:.14s;
  }
  .sep-btn:hover{border-color:var(--border-brass);color:var(--text-primary)}
  .sep-btn.active{background:var(--brass-soft);border-color:var(--brass);color:var(--text-primary)}
  .sep-sample{font-size:12.5px;font-weight:600;white-space:pre;letter-spacing:.2px}
  .sep-sample b{color:var(--brass-hi);font-weight:700}
  .sep-name{font-size:11px;color:var(--text-muted);margin-top:4px}

  /* Bubble Theme Swatches (Rich Visual Preview Cards) */
  .swatch-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
  .swatch{
    padding:12px;border-radius:12px;background:var(--bg-3);
    border:1px solid var(--border-subtle);text-align:left;cursor:pointer;
    transition:.16s;display:flex;flex-direction:column;gap:9px;
  }
  .swatch:hover{border-color:var(--border-brass);background:var(--bg-hover)}
  .swatch.active{
    border-color:var(--brass);background:rgba(214,180,114,.10);
    box-shadow:0 0 0 1px rgba(214,180,114,.26);
  }
  .swatch-stage{
    padding:10px;border-radius:8px;
    background:linear-gradient(145deg,#181512,#100e0c);
    border:1px solid rgba(255,255,255,.06);
  }
  .mini-bubble{
    display:inline-block;padding:4px 9px;font-size:12px;line-height:1.35;
    border-radius:2px 5px 5px 5px;font-weight:500;
  }
  .swatch-meta{display:flex;align-items:center;justify-content:space-between;gap:6px}
  .swatch .sname{font-size:13px;font-weight:600;color:var(--text-primary)}
  .swatch .sdesc{font-size:11.5px;color:var(--text-muted)}

  /* Three-State Matrix in Appearance Tab */
  .tri-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
  .tri-cell{
    padding:12px;border-radius:10px;background:var(--input);
    border:1px solid var(--border-subtle);display:flex;flex-direction:column;gap:8px;
  }
  .tri-label{font-size:11px;color:var(--text-muted);letter-spacing:.4px}

  /* ==================== Right Live HUD Preview Dock ==================== */
  .preview-dock{
    background:var(--bg-1);
    border-left:1px solid var(--border-subtle);
    display:flex;flex-direction:column;min-height:0;
  }
  .dock-header{
    height:var(--header-h);
    padding:0 16px;
    border-bottom:1px solid var(--border-subtle);
    display:flex;align-items:center;justify-content:space-between;gap:8px;
    flex-shrink:0;
  }
  .dock-title{font-size:13px;font-weight:600;display:flex;align-items:center;gap:7px}
  .dock-scroll{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:14px}

  .hud-stage{
    border-radius:13px;padding:14px;
    border:1px solid rgba(244,234,218,.11);
    background:
      radial-gradient(ellipse at 18% 12%, rgba(214,180,114,.17), transparent 56%),
      radial-gradient(ellipse at 86% 88%, rgba(90,200,168,.11), transparent 55%),
      linear-gradient(160deg,#1d1916 0%,#110f0d 55%,#171411 100%);
    box-shadow:inset 0 1px 0 rgba(255,244,224,.06), 0 10px 26px rgba(0,0,0,.35);
  }
  .hud-label{
    font-size:10.5px;letter-spacing:1.1px;color:rgba(240,230,214,.52);
    margin-bottom:9px;display:flex;justify-content:space-between;align-items:center;
    font-family:var(--font-mono);
  }
  .hud-row{display:flex;align-items:center;gap:8px}
  .hero-ico{
    width:30px;height:30px;border-radius:6px;flex-shrink:0;
    background:linear-gradient(135deg,#3e3327,#1c1713);
    border:1px solid rgba(214,180,114,.45);
    color:#e4c485;display:flex;align-items:center;justify-content:center;
    font-size:11.5px;font-weight:700;
  }
  .native-bubble{
    background:linear-gradient(180deg,#f4ece1,#e5d9c4);color:#171512;
    padding:5px 10px;border-radius:5px;font-size:12.5px;font-weight:500;
    box-shadow:0 3px 10px rgba(0,0,0,.45);
  }
  .trans-pill{
    display:inline-block;margin:5px 0 0 38px;max-width:250px;line-height:1.4;
    transition:.15s;
  }
  .hud-sep{border-top:1px dashed rgba(240,230,214,.12);margin:13px 0 11px}
  .chat-row{display:flex;align-items:flex-start;gap:8px}
  .chat-who{font-size:11px;color:#c9bfb0;margin-bottom:2px}
  .chat-who span{color:#6ad4b6}
  .chat-bubble{
    background:#ece5d8;color:#1c1916;padding:5px 9px;border-radius:4px;
    font-size:12.5px;font-weight:500;line-height:1.45;
  }
  .hover-orig-hint{
    font-size:11px;color:#a89e8f;margin-top:4px;
  }

  /* Simulated In-Game Input Bar */
  .sim-input-bar{
    display:flex;align-items:center;gap:7px;
    padding:7px 9px;border-radius:7px;
    background:rgba(12,11,9,.86);border:1px solid rgba(240,230,214,.16);
    font-size:12px;
  }
  .sim-input-tag{font-size:10.5px;color:#78d8bc;font-weight:600;flex-shrink:0}
  .sim-input-text{flex:1;min-width:0;color:#efe6d8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .sim-dot{width:8px;height:8px;border-radius:50%;background:var(--jade);flex-shrink:0}
  .sim-status{font-size:11px;color:#e8cfa0;margin-bottom:5px;display:flex;justify-content:space-between;align-items:center}

  /* Active Profile Summary inside Right Dock */
  .summary-card{
    background:var(--bg-2);border:1px solid var(--border-subtle);
    border-radius:12px;padding:13px 14px;
  }
  .summary-title{font-size:12px;font-weight:600;color:var(--text-secondary);margin-bottom:9px;display:flex;justify-content:space-between;align-items:center}
  .summary-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}
  .sum-item{
    padding:7px 9px;border-radius:8px;background:var(--input);
    border:1px solid var(--border-subtle);
  }
  .sum-item.wide{grid-column:1 / -1;display:flex;align-items:center;justify-content:space-between;gap:10px}
  .sum-k{font-size:10.5px;color:var(--text-muted)}
  .sum-v{font-size:12px;font-weight:500;color:var(--text-primary);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .sum-v.ok{color:var(--jade)}
  .sum-v.warn{color:var(--warn)}
  .sum-v.bad{color:var(--bad)}
  .dot-legend{display:flex;flex-wrap:wrap;gap:6px 10px;margin-top:6px;font-size:11.5px;color:var(--text-muted)}
  .dot-legend span{display:inline-flex;align-items:center;gap:5px}
  .ldot{width:7px;height:7px;border-radius:50%;display:inline-block;flex-shrink:0}

  /* ==================== Glossary Explorer ==================== */
  .glossary-tools{display:flex;align-items:center;gap:10px;margin-bottom:10px}
  .search-wrap{position:relative;flex:1;min-width:0}
  .search-wrap svg{
    position:absolute;left:11px;top:50%;transform:translateY(-50%);
    width:15px;height:15px;stroke:var(--text-muted);fill:none;stroke-width:1.8;pointer-events:none;
  }
  .search-wrap input{padding-left:34px;padding-right:34px}
  .search-clear{
    position:absolute;right:7px;top:50%;transform:translateY(-50%);
    width:24px;height:24px;border:0;border-radius:6px;background:transparent;
    color:var(--text-muted);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;
  }
  .search-clear:hover{background:var(--bg-3);color:var(--text-primary)}
  .cat-bar{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
  .cat-chip{
    padding:4px 10px;border-radius:999px;font-size:11.5px;cursor:pointer;
    background:var(--bg-2);border:1px solid var(--border-subtle);color:var(--text-secondary);
    transition:.14s;display:inline-flex;align-items:center;gap:5px;
  }
  .cat-chip:hover{border-color:var(--border-brass);color:var(--text-primary)}
  .cat-chip.active{background:var(--brass-soft);border-color:var(--brass);color:var(--brass-hi);font-weight:500}
  .cat-chip em{font-style:normal;font-family:var(--font-mono);font-size:10.5px;opacity:.72}
  .g-table-wrap{overflow-x:auto}
  .g-table{width:100%;border-collapse:collapse;font-size:12.5px}
  .g-table th{
    text-align:left;padding:9px 14px;font-size:11px;font-weight:600;letter-spacing:.4px;
    color:var(--text-muted);background:rgba(15,14,12,.55);
    border-bottom:1px solid var(--border-subtle);white-space:nowrap;
  }
  .g-table td{
    padding:9px 14px;border-bottom:1px solid var(--border-subtle);vertical-align:middle;
  }
  .g-table tr:last-child td{border-bottom:0}
  .g-table tbody tr:hover{background:rgba(244,234,218,.028)}
  .g-en{font-family:var(--font-mono);font-size:12px;color:var(--text-primary);word-break:break-word}
  .g-zh{color:var(--text-primary);font-weight:500}
  .g-aliases{display:flex;flex-wrap:wrap;gap:4px;margin-top:3px}
  .alias-tag{
    font-size:10.5px;color:var(--text-muted);background:var(--input);
    border:1px solid var(--border-subtle);border-radius:4px;padding:0 5px;
  }
  .g-ops{display:flex;align-items:center;gap:5px;justify-content:flex-end;white-space:nowrap}
  .pager{
    display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
    padding:10px 14px;border-top:1px solid var(--border-subtle);
    background:rgba(15,14,12,.4);font-size:12px;color:var(--text-muted);
  }
  .pager-ctrl{display:flex;align-items:center;gap:8px}
  .kpi-card.clickable{cursor:pointer;transition:border-color .15s}
  .kpi-card.clickable:hover{border-color:var(--border-brass)}

  /* ==================== Sandbox & Diagnostics ==================== */
  .samples{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
  .test-result{
    margin-top:14px;border-radius:11px;padding:15px 16px;
    background:var(--input);border:1px solid var(--border-default);
    min-height:92px;
  }
  .test-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px}
  .test-dst{font-size:16px;font-weight:500;color:var(--text-primary);line-height:1.5;word-break:break-word}
  .test-back{
    margin-top:9px;padding-top:9px;border-top:1px dashed var(--border-subtle);
    font-size:12.5px;color:var(--text-secondary);display:flex;justify-content:space-between;gap:10px;
  }
  .term-tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;padding-top:9px;border-top:1px dashed var(--border-subtle)}
  .history-list{display:flex;flex-direction:column}
  .hist-item{
    display:flex;align-items:center;justify-content:space-between;gap:12px;
    padding:10px 18px;border-bottom:1px solid var(--border-subtle);cursor:pointer;transition:.14s;
  }
  .hist-item:last-child{border-bottom:0}
  .hist-item:hover{background:rgba(244,234,218,.03)}
  .hist-src{font-size:12px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .hist-dst{font-size:13px;color:var(--text-primary);font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

  .live-bar{
    display:flex;align-items:center;justify-content:space-between;gap:12px;
    margin-bottom:14px;padding:9px 14px;border-radius:10px;
    background:var(--bg-2);border:1px solid var(--border-subtle);
  }
  .live-left{display:flex;align-items:center;gap:9px;font-size:12px;color:var(--text-secondary)}
  .live-pulse{
    width:8px;height:8px;border-radius:50%;background:var(--jade);
    box-shadow:0 0 8px rgba(90,200,168,.55);
  }
  .live-pulse.paused{background:var(--warn);box-shadow:none}
  .live-pulse.offline{background:var(--bad);box-shadow:none}

  /* KPI Grid */
  .kpi-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:18px}
  .kpi-card{
    background:var(--bg-2);border:1px solid var(--border-subtle);border-radius:12px;
    padding:13px 14px;box-shadow:var(--highlight-top);
  }
  .kpi-k{font-size:11.5px;color:var(--text-muted)}
  .kpi-v{
    font-size:19px;font-weight:600;font-family:var(--font-mono);
    font-variant-numeric:tabular-nums;margin-top:4px;color:var(--text-primary);
  }
  .kpi-sub{font-size:11px;color:var(--text-muted);margin-top:3px}
  .bar-track{height:4px;border-radius:99px;background:rgba(244,234,218,.08);margin-top:7px;overflow:hidden}
  .bar-fill{height:100%;background:var(--jade);border-radius:99px;width:0%;transition:width .3s}

  .kv-row{
    display:flex;align-items:center;justify-content:space-between;gap:14px;
    padding:11px 18px;border-bottom:1px solid var(--border-subtle);font-size:12.5px;
  }
  .kv-row:last-child{border-bottom:0}
  .kv-k{color:var(--text-muted);flex-shrink:0}
  .kv-v{
    display:flex;align-items:center;gap:8px;min-width:0;
    color:var(--text-primary);text-align:right;
  }
  .kv-v span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

  .cmd-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
  .cmd-card{
    padding:12px 13px;border-radius:10px;background:var(--input);
    border:1px solid var(--border-subtle);
  }
  .cmd-card code{font-size:12.5px;color:var(--brass-hi);font-weight:600}
  .cmd-card p{margin:5px 0 0;font-size:11.5px;color:var(--text-muted);line-height:1.45}

  /* ==================== Docked Unsaved Bar & Toast ==================== */
  .unsaved-bar{
    display:none;flex-shrink:0;
    align-items:center;justify-content:space-between;gap:12px;
    padding:10px 26px;
    background:#1b1713;border-top:1px solid var(--border-brass);
    box-shadow:0 -8px 24px rgba(0,0,0,.38);
  }
  .unsaved-bar.show{display:flex}
  .unsaved-left{display:flex;align-items:center;gap:10px}
  .unsaved-right{display:flex;align-items:center;gap:8px}
  .unsaved-dot{width:8px;height:8px;border-radius:50%;background:var(--brass);box-shadow:0 0 8px rgba(214,180,114,.75)}
  .unsaved-text{font-size:12.5px;color:var(--text-primary);white-space:nowrap}

  #toast{
    position:fixed;right:22px;bottom:22px;z-index:99;
    background:#1e1a16;color:var(--text-primary);border:1px solid var(--brass);
    border-radius:10px;padding:10px 16px;font-size:12.5px;opacity:0;
    transform:translateY(8px);
    box-shadow:0 12px 32px rgba(0,0,0,.58);transition:opacity .18s, transform .18s;pointer-events:none;
  }
  #toast.show{opacity:1;transform:translateY(0)}

  .hidden{display:none !important}
  .dimmed{opacity:.48;pointer-events:none}

  /* ==================== Responsive Breakpoints ==================== */
  @media (max-width:1200px){
    .app{grid-template-columns:216px minmax(0,1fr)}
    .preview-dock{display:none}
    .metric-strip{display:none}
  }
  @media (max-width:820px){
    body{overflow:auto}
    .app{grid-template-columns:1fr;height:auto;min-height:100vh;overflow:visible}
    .sidebar{border-right:0;border-bottom:1px solid var(--border-subtle)}
    .nav-scroll{display:flex;gap:6px;overflow-x:auto;padding:8px 12px}
    .nav-group{display:flex;gap:4px;margin:0}
    .nav-label,.sidebar-footer,.nav-kbd{display:none}
    .nav-item{width:auto;padding:7px 11px;margin:0}
    .nav-item.active::before{display:none}
    .content-scroll{overflow:visible;padding:16px 16px 88px}
    .prov-grid,.field-grid,.swatch-grid,.tri-grid,.kpi-grid,.cmd-grid{grid-template-columns:1fr}
    .sep-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
    .setting-row{flex-direction:column;align-items:flex-start;gap:10px}
    .unsaved-bar{position:sticky;bottom:0;padding:10px 16px}
  }
</style>
</head>
<body>

<div class="app">
  <!-- ==================== LEFT NAVIGATION RAIL ==================== -->
  <aside class="sidebar">
    <div class="brand-box">
      <div class="emblem">译</div>
      <div class="brand-meta">
        <div class="brand-name">通译 <span id="brand_ver" class="brand-ver">WORKBENCH</span></div>
        <div class="brand-sub">Deadlock 全球多语聊天翻译</div>
      </div>
    </div>

    <div class="bridge-card">
      <div class="bridge-top">
        <div class="status-dot-wrap">
          <span id="bridge_dot" class="sdot"></span>
          <span id="bridge_pill">连接中…</span>
        </div>
        <button type="button" id="btn_reload" class="icon-btn" title="刷新桥状态">
          <svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg>
        </button>
      </div>
      <div id="bridge_active" class="bridge-detail">等待翻译桥响应…</div>
      <div id="bridge_mod" class="bridge-mod">等待游戏端连接</div>
    </div>

    <nav class="nav-scroll" role="tablist" aria-label="设置分类">
      <div class="nav-group">
        <div class="nav-label">配置中心</div>
        <button type="button" class="nav-item active" data-tab="engine" role="tab" aria-selected="true">
          <svg viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>
          <span class="nav-text">模型与引擎</span>
          <span id="nav_key_alert" class="nav-badge hidden" title="尚未配置 API Key"></span>
          <span class="nav-kbd">1</span>
        </button>
        <button type="button" class="nav-item" data-tab="chat" role="tab" aria-selected="false">
          <svg viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
          <span class="nav-text">聊天与翻译</span>
          <span class="nav-kbd">2</span>
        </button>
        <button type="button" class="nav-item" data-tab="appearance" role="tab" aria-selected="false">
          <svg viewBox="0 0 24 24"><circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.12-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.56-2.5 5.56-5.55C22 6.01 17.5 2 12 2Z"/></svg>
          <span class="nav-text">外观与气泡</span>
          <span class="nav-kbd">3</span>
        </button>
      </div>

      <div class="nav-group">
        <div class="nav-label">工具与运维</div>
        <button type="button" class="nav-item" data-tab="glossary" role="tab" aria-selected="false">
          <svg viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
          <span class="nav-text">术语词库</span>
          <span class="nav-kbd">4</span>
        </button>
        <button type="button" class="nav-item" data-tab="sandbox" role="tab" aria-selected="false">
          <svg viewBox="0 0 24 24"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>
          <span class="nav-text">多语试翻</span>
          <span class="nav-kbd">5</span>
        </button>
        <button type="button" class="nav-item" data-tab="system" role="tab" aria-selected="false">
          <svg viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
          <span class="nav-text">状态与诊断</span>
          <span class="nav-kbd">6</span>
        </button>
      </div>
    </nav>

    <div class="sidebar-footer">
      <div>游戏内零弹窗 · 免鼠标快捷命令</div>
      <div class="cmd-line"><span>暂停 / 恢复</span><span><code>/ty off</code> <code>/ty on</code></span></div>
    </div>
  </aside>

  <!-- ==================== CENTER MAIN WORKSPACE ==================== -->
  <main class="main-pane">
    <header class="workspace-header">
      <div class="wh-left">
        <div id="wh_title" class="wh-title">模型与引擎</div>
        <div id="wh_desc" class="wh-desc">服务商、端点地址、模型 ID 与本机密钥</div>
      </div>
      <div class="wh-right">
        <div class="metric-strip">
          <span>收<b id="m_latin">-</b></span>
          <span class="metric-div"></span>
          <span>发<b id="m_latout">-</b></span>
          <span class="metric-div"></span>
          <span>命中<b id="m_cache">-</b></span>
        </div>
        <button type="button" id="save" class="btn primary" disabled>
          <svg viewBox="0 0 24 24"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/></svg>
          <span>保存并热生效</span>
          <span class="btn-kbd">Ctrl+S</span>
        </button>
      </div>
    </header>

    <div id="ver_mismatch_banner" class="mismatch-banner hidden" role="alert">
      <span id="ver_mismatch_text">检测到游戏端 Mod 与翻译桥版本不一致，请同时更新 VPK 与启动器目录。</span>
      <button type="button" class="btn sm ghost" data-jump="system">查看诊断</button>
    </div>

    <div class="content-scroll">
      <!-- ==================== TAB 1: MODEL & ENGINE ==================== -->
      <section class="tab-panel active" id="panel-engine" inert>
        <div class="section-block">
          <div class="section-head">
            <div class="section-title">翻译服务商</div>
            <div class="section-sub">选择 DeepSeek 云端低延迟或本机 Ollama 离线隐私模式</div>
          </div>

          <div class="prov-grid">
            <button type="button" class="prov-btn" data-prov="deepseek">
              <div class="prov-top">
                <div class="prov-ico"><svg viewBox="0 0 24 24"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/></svg></div>
                <span class="prov-tag">默认推荐</span>
              </div>
              <div class="pname">DeepSeek 云端</div>
              <div class="pdesc">官方 API 极速低延迟、不占本机显存，按量计费</div>
            </button>

            <button type="button" class="prov-btn" data-prov="local">
              <div class="prov-top">
                <div class="prov-ico"><svg viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg></div>
                <span class="prov-tag">离线隐私</span>
              </div>
              <div class="pname">本地 Ollama</div>
              <div class="pdesc">聊天完全不出本机、零 API 费用，无需配置密钥</div>
            </button>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div class="section-title">端点与模型配置</div>
            <div id="model_section_sub" class="section-sub">DeepSeek 官方现役模型可直接下拉选择</div>
          </div>

          <div class="panel panel-pad">
            <div class="field-grid">
              <div class="field">
                <div class="field-label">
                  <label for="base_url">API 端点 (Base URL)</label>
                </div>
                <input type="text" id="base_url" class="mono" spellcheck="false" autocomplete="off"
                       placeholder="https://api.deepseek.com/v1">
              </div>

              <div class="field">
                <div class="field-label">
                  <label for="model">翻译模型</label>
                </div>
                <div class="input-group">
                  <select id="model" class="mono"></select>
                  <button type="button" id="btn_models" class="btn h38 hidden">
                    <svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                    <span>刷新模型</span>
                  </button>
                </div>
              </div>
            </div>

            <div id="direct_deepseek_field" class="setting-row clickable" data-toggle="direct_deepseek" style="margin:14px -18px -16px;padding:13px 18px;border-top:1px solid var(--border-subtle);border-bottom:0">
              <div class="row-info">
                <div class="row-title">直连 DeepSeek（绕过系统代理）<span class="pill ok">低延迟推荐</span></div>
                <div class="row-desc">避免海外代理/加速器绕路导致翻译延迟暴增；如你的网络必须经代理才能访问 DeepSeek 再关闭</div>
              </div>
              <div class="row-ctrl"><div class="switch"></div></div>
            </div>

            <div id="keep_alive_field" class="hidden" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border-subtle);display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap">
              <div>
                <div class="row-title">本地模型常驻显存 (keep_alive)</div>
                <div class="row-desc">控制 Ollama 空闲后保持模型在显存中的时长，避免每局重新加载</div>
              </div>
              <div class="seg" id="keep_alive_seg">
                <button type="button" data-val="5m">5 分钟</button>
                <button type="button" data-val="30m">30 分钟</button>
                <button type="button" data-val="60m">60 分钟</button>
                <button type="button" data-val="-1">常驻不卸</button>
              </div>
            </div>
          </div>
        </div>

        <div class="section-block" id="key_section">
          <div class="section-head">
            <div class="section-title">访问凭证（API Key）</div>
            <span id="s_key" class="pill">-</span>
          </div>

          <div class="panel panel-pad">
            <div class="field">
              <div class="field-label">
                <label for="api_key">DeepSeek API Key（填一次永久生效，支持环境变量占位 <code>${DEEPSEEK_API_KEY}</code>）</label>
              </div>
              <div class="input-group">
                <input type="password" id="api_key" class="mono" spellcheck="false" autocomplete="off"
                       placeholder="sk-...">
                <button type="button" id="btn_eye" class="btn h38">显示</button>
                <button type="button" id="btn_clear_key" class="btn h38 ghost">清空</button>
              </div>
              <div class="help-note">
                · 可在 <b>platform.deepseek.com</b> 创建密钥；仅保存在本机 <code>%APPDATA%\deadlock-tongyi\settings.json</code>，不会向浏览器回传明文。
              </div>
            </div>
          </div>
        </div>

        <div style="display:flex;justify-content:flex-end">
          <button type="button" class="btn ghost" data-jump="sandbox">
            <span>前往「多语试翻」验证连通性与延迟</span>
            <svg viewBox="0 0 24 24"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
          </button>
        </div>
      </section>

      <!-- ==================== TAB 2: CHAT & TRANSLATION ==================== -->
      <section class="tab-panel" id="panel-chat" inert>
        <div class="section-block">
          <div class="section-head">
            <div class="section-title">双向翻译开关与术语保护</div>
            <div class="section-sub">全语种对称架构 · 接收任意语言 ↔ 发送任意语言</div>
          </div>

          <div class="panel">
            <div class="setting-row clickable" data-toggle="receive_enabled" id="t_receive">
              <div class="row-info">
                <div class="row-title"><span id="t_recv_title">接收翻译（任意语言 → 简体中文）</span></div>
                <div class="row-desc">自动识别英/中/日/韩/俄/法/德/西/泰等全部语种，译为下方配置的接收目标语言</div>
              </div>
              <div class="row-ctrl"><div class="switch"></div></div>
            </div>

            <div class="setting-row clickable" data-toggle="send_enabled" id="t_send">
              <div class="row-info">
                <div class="row-title"><span id="t_send_title">发送翻译（任意语言 → 英文）</span></div>
                <div id="t_send_desc" class="row-desc">在聊天框输入任意语言按触发键，自动就地转写为配置的发送目标语言（gg/wp 等短词不误触）</div>
              </div>
              <div class="row-ctrl"><div class="switch"></div></div>
            </div>

            <div class="setting-row clickable" data-toggle="glossary" id="t_glossary">
              <div class="row-info">
                <div class="row-title">
                  <span>Deadlock 术语表保护</span>
                  <button type="button" id="glossary_pill" class="pill brass" style="cursor:pointer" title="查看全部术语词库">术语库就绪</button>
                </div>
                <div class="row-desc">默认开启。可直译专名和常用短句，保护保留词，为模型提示英雄、装备和黑话（如 mid boss → 大怪）。关闭后使用普通翻译。</div>
              </div>
              <div class="row-ctrl"><div class="switch"></div></div>
            </div>

            <div class="setting-row clickable" data-toggle="show_original_on_hover" id="t_hover">
              <div class="row-info">
                <div class="row-title">悬停查看原文</div>
                <div class="row-desc">选择「只显示译文」模式时，鼠标悬停聊天行可浮现原始消息文本</div>
              </div>
              <div class="row-ctrl"><div class="switch"></div></div>
            </div>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div class="section-title">目标语言、显示格式与触发键</div>
            <div class="section-sub">右侧实时预览区会同步展示每一项更改的效果</div>
          </div>

          <div class="panel">
            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">接收目标语言</div>
                <div class="row-desc">收到任意语种聊天时翻译为哪种语言（已是该语种自动跳过不重复显示）</div>
              </div>
              <div class="row-ctrl">
                <div class="seg lang-seg" id="receive_target_seg">
                  <button type="button" data-val="zh">简中</button>
                  <button type="button" data-val="zh-TW">繁中</button>
                  <button type="button" data-val="en">英文</button>
                  <button type="button" data-val="ja">日语</button>
                  <button type="button" data-val="ko">韩语</button>
                  <button type="button" data-val="ru">俄语</button>
                  <button type="button" data-val="th">泰语</button>
                </div>
              </div>
            </div>

            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">收到的译文显示</div>
                <div class="row-desc">控制聊天框中收到跨语种消息后的排版方式</div>
              </div>
              <div class="row-ctrl">
                <div class="seg" id="display_mode_seg">
                  <button type="button" data-val="bilingual">双语（译文 + 原文）</button>
                  <button type="button" id="disp_opt_replace" data-val="replace">只显示译文</button>
                </div>
              </div>
            </div>

            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">发送目标语言</div>
                <div class="row-desc">聊天框输入任意语言按触发键后，自动翻译为哪种语言发给队友</div>
              </div>
              <div class="row-ctrl">
                <div class="seg lang-seg" id="send_target_seg">
                  <button type="button" data-val="zh">简中</button>
                  <button type="button" data-val="zh-TW">繁中</button>
                  <button type="button" data-val="en">英文</button>
                  <button type="button" data-val="ja">日语</button>
                  <button type="button" data-val="ko">韩语</button>
                  <button type="button" data-val="ru">俄语</button>
                  <button type="button" data-val="th">泰语</button>
                </div>
              </div>
            </div>

            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">我发出去的消息</div>
                <div class="row-desc">输入任意语言触发翻译后，写入聊天框的最终格式</div>
              </div>
              <div class="row-ctrl">
                <div class="seg" id="outgoing_mode_seg">
                  <button type="button" id="out_opt_bi" data-val="bilingual">双语对照</button>
                  <button type="button" id="out_opt_only" data-val="english_only">只发英文</button>
                </div>
              </div>
            </div>

            <div class="setting-row stacked">
              <div class="row-info">
                <div class="row-title">双语之间的分隔符</div>
                <div class="row-desc">所有分隔符两端均自动保留空格，同时作用于收发双方的双语对照</div>
              </div>
              <div class="sep-grid" id="separator_grid">
                <button type="button" class="sep-btn" data-val="full">
                  <div class="sep-sample">原文 <b>｜</b> 译文</div>
                  <div class="sep-name">全角竖线 · 两端留空</div>
                </button>
                <button type="button" class="sep-btn" data-val="dot">
                  <div class="sep-sample">原文 <b>·</b> 译文</div>
                  <div class="sep-name">轻量圆点 · 两端留空</div>
                </button>
                <button type="button" class="sep-btn" data-val="arrow">
                  <div class="sep-sample">原文 <b>›</b> 译文</div>
                  <div class="sep-name">方向箭头 · 两端留空</div>
                </button>
                <button type="button" class="sep-btn" data-val="space">
                  <div class="sep-sample">原文   译文</div>
                  <div class="sep-name">纯双空格</div>
                </button>
              </div>
            </div>

            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">发送翻译触发键</div>
                <div class="row-desc">打完消息后连续敲击空格的次数，防误触可调为三下</div>
              </div>
              <div class="row-ctrl">
                <div class="seg" id="trigger_seg">
                  <button type="button" data-val="double_space">连按两下空格（推荐）</button>
                  <button type="button" data-val="triple_space">连按三下空格</button>
                </div>
              </div>
            </div>

            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">上下文消歧（仅收到消息）</div>
                <div class="row-desc">附带前几句聊天语境，让 on him / push / no 等短句更准确</div>
              </div>
              <div class="row-ctrl">
                <div class="seg" id="context_rounds_seg">
                  <button type="button" data-val="0">不带（省 Token）</button>
                  <button type="button" data-val="1">1 轮（推荐）</button>
                  <button type="button" data-val="2">2 轮</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- ==================== TAB 3: APPEARANCE & BUBBLES ==================== -->
      <section class="tab-panel" id="panel-appearance" inert>
        <div class="section-block">
          <div class="section-head">
            <div class="section-title">头顶气泡主题风格</div>
            <div class="section-sub">保存后约 15 秒经心跳热同步进游戏，无需重打包 VPK</div>
          </div>

          <div class="swatch-grid">
            <button type="button" class="swatch" data-btheme="noir">
              <div class="swatch-stage">
                <div class="mini-bubble" style="background:rgba(20,18,16,0.92);color:#f3ebdc;border:1px solid rgba(214,180,114,0.3);border-left:3px solid #d6b472">他残血，现在冲大怪！</div>
              </div>
              <div class="swatch-meta">
                <span class="sname">墨曜暖金</span>
                <span class="pill brass" style="font-size:10px;padding:1px 6px">推荐</span>
              </div>
              <div class="sdesc">深炭墨底 · 做旧黄铜左条 · 贴合 Deadlock 暗黑神秘学风格</div>
            </button>

            <button type="button" class="swatch" data-btheme="soul">
              <div class="swatch-stage">
                <div class="mini-bubble" style="background:rgba(16,22,20,0.92);color:#eaf4f0;border:1px solid rgba(90,200,168,0.3);border-left:3px solid #5ac8a8">他残血，现在冲大怪！</div>
              </div>
              <div class="swatch-meta">
                <span class="sname">炭影魂绿</span>
                <span class="pill ok" style="font-size:10px;padding:1px 6px">冷调</span>
              </div>
              <div class="sdesc">暗石绿底 · 灵魂青绿左条 · 呼应游戏内魂力色彩体系</div>
            </button>

            <button type="button" class="swatch" data-btheme="parchment">
              <div class="swatch-stage">
                <div class="mini-bubble" style="background:rgba(229,219,200,0.96);color:#1a1714;border:1px solid rgba(90,74,48,0.3);border-left:3px solid #a8823c">他残血，现在冲大怪！</div>
              </div>
              <div class="swatch-meta">
                <span class="sname">暖纸融合</span>
                <span class="pill" style="font-size:10px;padding:1px 6px">浅底</span>
              </div>
              <div class="sdesc">羊皮纸浅底 · 炭黑墨水字 · 与原生英文气泡色调统一</div>
            </button>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div class="section-title">字号与排版规范</div>
            <div class="section-sub">显式现代中文字体栈（Noto Sans SC / HarmonyOS Sans SC / Microsoft YaHei UI）</div>
          </div>

          <div class="panel">
            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">头顶气泡译文字号</div>
                <div class="row-desc">默认 14px 兼顾 1080p 与 2K 清晰度；高分屏推荐 15px 或 16px</div>
              </div>
              <div class="row-ctrl">
                <div class="seg brass-fill" id="size_seg">
                  <button type="button" data-size="13">13px</button>
                  <button type="button" data-size="14">14px</button>
                  <button type="button" data-size="15">15px</button>
                  <button type="button" data-size="16">16px</button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div class="section-title">三态可读性矩阵</div>
            <div class="section-sub">确保正常译文、翻译中占位与失败提示在实战中一眼区分</div>
          </div>

          <div class="tri-grid">
            <div class="tri-cell">
              <div class="tri-label">NORMAL · 正常译文</div>
              <div><span id="tri_normal" style="display:inline-block;padding:4px 10px">中路没人，去拿魂瓮</span></div>
            </div>
            <div class="tri-cell">
              <div class="tri-label">PENDING · 翻译中占位</div>
              <div><span id="tri_pending" style="display:inline-block;padding:4px 10px">···</span></div>
            </div>
            <div class="tri-cell">
              <div class="tri-label">FAILED · 失败提示</div>
              <div><span id="tri_failed" style="display:inline-block;padding:4px 10px">翻译失败</span></div>
            </div>
          </div>
        </div>
      </section>

      <!-- ==================== TAB 4: GLOSSARY EXPLORER ==================== -->
      <section class="tab-panel" id="panel-glossary">
        <div class="section-block">
          <div class="section-head">
            <div class="section-title">Deadlock 术语与短语词库</div>
            <div id="glossary_meta" class="section-sub">从 Deadlock 本地化与社区黑话自动加载</div>
          </div>

          <div class="glossary-tools">
            <div class="search-wrap">
              <svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
              <input type="text" id="glossary_q" placeholder="搜索英文、中文译名或玩家别名（如 Warden / 火男 / 魂瓮 / Broadway / 越塔）…">
              <button type="button" id="glossary_clear" class="search-clear hidden" title="清空搜索">✕</button>
            </div>
            <button type="button" id="glossary_reload" class="btn h38 ghost">刷新</button>
          </div>

          <div id="glossary_cats" class="cat-bar"></div>

          <div class="panel">
            <div class="g-table-wrap">
              <table class="g-table">
                <thead>
                  <tr>
                    <th style="width:34%">英文 / 原文</th>
                    <th style="width:38%">中文译名与别名</th>
                    <th style="width:13%">分类</th>
                    <th style="width:15%;text-align:right">快捷操作</th>
                  </tr>
                </thead>
                <tbody id="glossary_body">
                  <tr><td colspan="4" style="text-align:center;color:var(--text-muted);padding:26px">正在加载术语词库…</td></tr>
                </tbody>
              </table>
            </div>
            <div class="pager">
              <span id="glossary_range">共 0 条</span>
              <div class="pager-ctrl">
                <button type="button" id="glossary_prev" class="btn sm ghost">上一页</button>
                <span id="glossary_page" class="mono">1 / 1</span>
                <button type="button" id="glossary_next" class="btn sm ghost">下一页</button>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- ==================== TAB 5: MULTI-LANG SANDBOX ==================== -->
      <section class="tab-panel" id="panel-sandbox">
        <div class="section-block">
          <div class="section-head">
            <div class="section-title">多语双向实时试翻</div>
            <div id="glossary_badge" class="section-sub">术语库就绪</div>
          </div>

          <div class="panel panel-pad">
            <div class="samples">
              <button type="button" class="chip sample-btn" data-text="he is low, dive him"><span class="lang-tag">EN</span>英文黑话</button>
              <button type="button" class="chip sample-btn" data-text="он лоу, дави его"><span class="lang-tag">RU</span>俄语喊话</button>
              <button type="button" class="chip sample-btn" data-text="ミッドいない、壺手伝って"><span class="lang-tag">JA</span>日语喊话</button>
              <button type="button" class="chip sample-btn" data-text="미드 비었음 항아리 도와줘"><span class="lang-tag">KO</span>韩语喊话</button>
              <button type="button" class="chip sample-btn" data-text="กลางไม่มีคน ช่วยตีบอส"><span class="lang-tag">TH</span>泰语喊话</button>
              <button type="button" class="chip sample-btn" data-text="à l'aide mid, il est très low"><span class="lang-tag">FR</span>法语喊话</button>
              <button type="button" class="chip sample-btn" data-text="别送了，抱团打大怪"><span class="lang-tag">ZH</span>中文喊话</button>
            </div>

            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px">
              <span style="font-size:12px;color:var(--text-muted)">目标语言（任意源语种均可互译）</span>
              <div class="seg lang-seg" id="sandbox_target_seg">
                <button type="button" data-val="" class="active">自动</button>
                <button type="button" data-val="zh">简中</button>
                <button type="button" data-val="zh-TW">繁中</button>
                <button type="button" data-val="en">英文</button>
                <button type="button" data-val="ja">日语</button>
                <button type="button" data-val="ko">韩语</button>
                <button type="button" data-val="ru">俄语</button>
                <button type="button" data-val="th">泰语</button>
              </div>
            </div>

            <div class="input-group">
              <input type="text" id="test_input" value="he is low, dive him" placeholder="输入任意语言短句（中/英/日/韩/俄/法/德/西/泰…），按 Enter 立即试翻…">
              <button type="button" id="test" class="btn primary h38">
                <svg viewBox="0 0 24 24"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                <span>试翻一句</span>
              </button>
            </div>

            <div class="test-result" id="s_test">
              <div style="color:var(--text-muted);font-size:12.5px">点击上方预设语料或「试翻一句」，端到端验证当前 API Key、网络延迟与 Deadlock 术语表对齐效果。</div>
            </div>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div class="section-title">本次会话试翻记录</div>
            <div class="section-sub">点击任意记录可重新载入测试，便于切换模型对比效果</div>
          </div>
          <div class="panel">
            <div id="sandbox_history" class="history-list">
              <div style="padding:18px;text-align:center;color:var(--text-muted);font-size:12.5px">暂无记录，运行一次试翻后会显示在这里</div>
            </div>
          </div>
        </div>
      </section>

      <!-- ==================== TAB 5: SYSTEM & DIAGNOSTICS ==================== -->
      <section class="tab-panel" id="panel-system">
        <div class="live-bar">
          <div class="live-left">
            <span id="diag_live_pulse" class="live-pulse"></span>
            <span id="diag_live_label">LIVE · 每 5 秒实时更新遥测（不影响未保存的表单修改）</span>
          </div>
          <div style="display:flex;align-items:center;gap:10px">
            <span id="diag_live_time" class="mono" style="font-size:11.5px;color:var(--text-muted)">--:--:--</span>
            <button type="button" id="btn_live_toggle" class="btn sm ghost">暂停实时</button>
          </div>
        </div>

        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-k">接收翻译延迟</div>
            <div id="kpi_latin" class="kpi-v">-</div>
            <div id="kpi_latin_sub" class="kpi-sub">任意语言 → 简体中文</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-k">发送翻译延迟</div>
            <div id="kpi_latout" class="kpi-v">-</div>
            <div id="kpi_latout_sub" class="kpi-sub">任意语言 → 英文</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-k">缓存命中率</div>
            <div id="kpi_cache" class="kpi-v">0%</div>
            <div class="bar-track"><div id="kpi_cache_bar" class="bar-fill"></div></div>
          </div>
          <div class="kpi-card clickable" data-jump="glossary" title="点击浏览全部术语词库">
            <div class="kpi-k">Deadlock 术语库 ↗</div>
            <div id="kpi_terms" class="kpi-v">-</div>
            <div id="kpi_phrases" class="kpi-sub">词条与常用短语</div>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div>
              <div class="section-title">运行环境与路径详情</div>
              <div class="section-sub">翻译桥实时遥测 · 一键复制诊断信息用于反馈排错（绝不含 API Key 明文）</div>
            </div>
            <button type="button" id="btn_copy_diag" class="btn sm primary">复制诊断信息</button>
          </div>
          <div class="panel">
            <div class="kv-row"><span class="kv-k">问题自检</span><div class="kv-v"><span id="s_issues">-</span></div></div>
            <div class="kv-row"><span class="kv-k">版本对齐</span><div class="kv-v"><span id="s_version">-</span></div></div>
            <div class="kv-row"><span class="kv-k">监听端口</span><div class="kv-v"><span id="s_port" class="mono">-</span></div></div>
            <div class="kv-row"><span class="kv-k">API Key 状态</span><div class="kv-v"><span id="s_diag_key">-</span></div></div>
            <div class="kv-row"><span class="kv-k">网络与代理</span><div class="kv-v"><span id="s_net">-</span></div></div>
            <div class="kv-row"><span class="kv-k">最近一次报错</span><div class="kv-v"><span id="s_last_err">-</span></div></div>
            <div class="kv-row"><span class="kv-k">当前翻译来源</span><div class="kv-v"><span id="s_provider">-</span></div></div>
            <div class="kv-row"><span class="kv-k">当前生效模型</span><div class="kv-v"><span id="s_model" class="mono">-</span></div></div>
            <div class="kv-row"><span class="kv-k">发送消息格式</span><div class="kv-v"><span id="s_format">-</span></div></div>
            <div class="kv-row"><span class="kv-k">本地显存状态</span><div class="kv-v"><span id="s_vram">-</span></div></div>
            <div class="kv-row">
              <span class="kv-k">用户配置文件</span>
              <div class="kv-v">
                <span id="s_file" class="mono">-</span>
                <button type="button" class="btn sm ghost" data-copy="s_file">复制</button>
              </div>
            </div>
            <div class="kv-row">
              <span class="kv-k">默认配置文件</span>
              <div class="kv-v">
                <span id="s_cfg" class="mono">-</span>
                <button type="button" class="btn sm ghost" data-copy="s_cfg">复制</button>
              </div>
            </div>
            <div class="kv-row">
              <span class="kv-k">启动器日志</span>
              <div class="kv-v">
                <span id="s_log" class="mono">-</span>
                <button type="button" class="btn sm ghost" data-copy="s_log">复制</button>
              </div>
            </div>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div class="section-title">游戏内零弹窗速查</div>
            <div class="section-sub">无需唤出鼠标或打开弹窗，直接在聊天框输入即可</div>
          </div>
          <div class="cmd-grid">
            <div class="cmd-card">
              <code>/ty off</code>
              <p>临时暂停接收与发送翻译（亦支持 <code>/通译 关</code>），指令自动清空不会发给队友。</p>
            </div>
            <div class="cmd-card">
              <code>/ty on</code>
              <p>立即恢复双向翻译（亦支持 <code>/通译 开</code>），并自动同步状态回配置工作台。</p>
            </div>
            <div class="cmd-card">
              <code>8px 状态灯</code>
              <div class="dot-legend">
                <span><i class="ldot" style="background:var(--jade)"></i>绿 就绪</span>
                <span><i class="ldot" style="background:var(--warn)"></i>黄 确认中</span>
                <span><i class="ldot" style="background:var(--bad)"></i>红 未连通</span>
                <span><i class="ldot" style="background:#7d7468"></i>灰 待检测</span>
              </div>
            </div>
          </div>
        </div>

        <div class="section-block">
          <div class="section-head">
            <div class="section-title">维护与重置</div>
            <div class="section-sub">谨慎操作</div>
          </div>
          <div class="panel">
            <div class="setting-row">
              <div class="row-info">
                <div class="row-title">恢复默认配置</div>
                <div class="row-desc">将所有翻译行为、气泡主题与模型来源还原至出厂默认值（需二次点击确认）</div>
              </div>
              <div class="row-ctrl">
                <button type="button" id="btn_reset" class="btn danger">恢复默认</button>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

    <!-- Docked Unsaved Changes Footer -->
    <div id="unsaved_bar" class="unsaved-bar" role="status" aria-live="polite">
      <div class="unsaved-left">
        <span class="unsaved-dot"></span>
        <span id="dirty_note" class="unsaved-text">有未保存的更改</span>
      </div>
      <div class="unsaved-right">
        <button type="button" id="btn_discard" class="btn sm ghost">放弃修改</button>
        <button type="button" id="save_float" class="btn sm primary">保存并热生效</button>
      </div>
    </div>
  </main>

  <!-- ==================== RIGHT LIVE PREVIEW DOCK ==================== -->
  <aside class="preview-dock">
    <div class="dock-header">
      <div class="dock-title">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="var(--brass)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
        <span>游戏内实时预览</span>
      </div>
      <div class="seg" id="preview_state_seg">
        <button type="button" data-pstate="normal" class="active">译文</button>
        <button type="button" data-pstate="pending">翻译中</button>
        <button type="button" data-pstate="failed">失败</button>
      </div>
    </div>

    <div class="dock-scroll">
      <div class="hud-stage">
        <div class="hud-label">
          <span>HUD TOP BAR · 头顶气泡</span>
          <span id="preview_theme_tag">墨曜暖金 · 14px</span>
        </div>
        <div class="hud-row">
          <div class="hero-ico">H</div>
          <div id="preview_native_bubble" class="native-bubble">he's low, dive mid boss now!</div>
        </div>
        <div id="preview_bubble" class="trans-pill">他残血，现在冲大怪！</div>

        <div class="hud-sep"></div>

        <div class="hud-label">
          <span>CHAT WINDOW · 收到消息</span>
          <span id="preview_recv_tag">双语</span>
        </div>
        <div class="chat-row">
          <div class="hero-ico" style="width:24px;height:24px;font-size:10.5px">A</div>
          <div style="min-width:0;flex:1">
            <div class="chat-who"><span>[友方]</span> Abrams</div>
            <div id="preview_chat" class="chat-bubble">mid no, grab urn ｜ 中路没人，去拿魂瓮</div>
            <div id="preview_hover_hint" class="hover-orig-hint hidden">悬停原文：mid no, grab urn</div>
          </div>
        </div>

        <div class="hud-sep"></div>

        <div class="hud-label">
          <span>CHAT INPUT · 发送转写</span>
          <span id="preview_trig_tag">空格 ×2</span>
        </div>
        <div class="sim-status">
          <span>通译 就绪</span>
          <span id="preview_out_tag" style="color:var(--text-muted);font-size:10.5px">中英都发</span>
        </div>
        <div class="sim-input-bar">
          <span class="sim-input-tag">[队伍]</span>
          <span id="preview_send" class="sim-input-text">绕后小心 ｜ watch out for flank</span>
          <span class="sim-dot" title="8px 游戏内状态灯"></span>
        </div>
      </div>

      <div class="summary-card">
        <div class="summary-title">
          <span>当前生效配置摘要</span>
          <span id="sync_badge" class="pill" style="font-size:10.5px;padding:1px 7px">读取配置中</span>
        </div>
        <div class="summary-grid">
          <div class="sum-item wide">
            <div style="min-width:0;flex:1">
              <div class="sum-k">翻译引擎与模型</div>
              <div id="sum_engine" class="sum-v mono">-</div>
            </div>
            <span id="sum_key" class="pill ok" style="font-size:11px;padding:1px 8px;flex-shrink:0">-</span>
          </div>
          <div class="sum-item">
            <div class="sum-k">收 / 发开关</div>
            <div id="sum_io" class="sum-v">-</div>
          </div>
          <div class="sum-item">
            <div class="sum-k">上下文 / 术语</div>
            <div id="sum_ctx" class="sum-v">-</div>
          </div>
        </div>
      </div>
    </div>
  </aside>
</div>

<div id="toast"></div>

<script>
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var toastTimer = null;

  var TAB_META = {
    engine:     { title: "模型与引擎", desc: "服务商、端点地址、模型 ID 与本机密钥" },
    chat:       { title: "聊天与翻译", desc: "全语种双向开关、收发目标语言、分隔符与触发键" },
    appearance: { title: "外观与气泡", desc: "头顶气泡视觉风格、字号与三态可读性" },
    glossary:   { title: "术语词库",   desc: "浏览与搜索 Deadlock 官方英雄、装备、黑话与短语" },
    sandbox:    { title: "多语试翻",   desc: "任意语种 ↔ 7 种目标语言端到端试翻与术语校验" },
    system:     { title: "状态与诊断", desc: "实时延迟、缓存命中率、路径与快捷命令" }
  };
  var TAB_ORDER = ["engine", "chat", "appearance", "glossary", "sandbox", "system"];
  var LANG_META = {
    zh:      { name: "简体中文", short: "简中", code: "ZH",
               recvNativeBubble: "he's low, dive mid boss now!",
               recvBubble: "他残血，现在冲大怪！",
               recvNativeChat: "mid no, grab urn",
               recvChat: "中路没人，去拿魂瓮",
               sendSrc: "he is low, help mid",
               sendDst: "他残血，来中路帮忙" },
    "zh-TW": { name: "繁體中文", short: "繁中", code: "TW",
               recvNativeBubble: "he's low, dive mid boss now!",
               recvBubble: "他殘血，現在衝大怪！",
               recvNativeChat: "mid no, grab urn",
               recvChat: "中路沒人，去拿魂甕",
               sendSrc: "别送了，抱团推",
               sendDst: "別送了，抱團推" },
    en:      { name: "英文", short: "英", code: "EN",
               recvNativeBubble: "он лоу, дави мид босса!",
               recvBubble: "he's low, dive mid boss!",
               recvNativeChat: "中路没人，去拿魂瓮",
               recvChat: "mid is open, grab urn",
               sendSrc: "绕后小心",
               sendDst: "watch out for flank" },
    ja:      { name: "日语", short: "日", code: "JA",
               recvNativeBubble: "he's low, dive mid boss now!",
               recvBubble: "ローだよ、今ミッドボス行こう！",
               recvNativeChat: "mid no, grab urn",
               recvChat: "ミッドいない、壺取って",
               sendSrc: "绕后小心",
               sendDst: "裏取り気をつけて" },
    ko:      { name: "韩语", short: "韩", code: "KO",
               recvNativeBubble: "he's low, dive mid boss now!",
               recvBubble: "개피야, 지금 미드 보스 가자!",
               recvNativeChat: "mid no, grab urn",
               recvChat: "미드 비었음, 항아리 챙겨",
               sendSrc: "绕后小心",
               sendDst: "뒤치기 조심해" },
    ru:      { name: "俄语", short: "俄", code: "RU",
               recvNativeBubble: "he's low, dive mid boss now!",
               recvBubble: "он лоу, пушим мид босса!",
               recvNativeChat: "mid no, grab urn",
               recvChat: "мид пусто, бери урну",
               sendSrc: "绕后小心",
               sendDst: "осторожно фланг" },
    th:      { name: "泰语", short: "泰", code: "TH",
               recvNativeBubble: "he's low, dive mid boss now!",
               recvBubble: "เลือดน้อยแล้ว ลุยบอสกลางเลย!",
               recvNativeChat: "mid no, grab urn",
               recvChat: "กลางไม่มีคน ไปเอาโถเลย",
               sendSrc: "绕后小心",
               sendDst: "ระวังอ้อมหลัง" }
  };
  var GLOSSARY_CATS = [
    { id: "all",     label: "全部",     cls: "" },
    { id: "hero",    label: "英雄",     cls: "brass" },
    { id: "item",    label: "装备",     cls: "ok" },
    { id: "slang",   label: "社区黑话", cls: "warn" },
    { id: "phrase",  label: "快捷短语", cls: "" },
    { id: "ability", label: "技能",     cls: "" },
    { id: "status",  label: "属性状态", cls: "" },
    { id: "keep",    label: "保留词",   cls: "" },
    { id: "ui",      label: "界面词条", cls: "" }
  ];
  var GLOSSARY_CAT_MAP = {};
  GLOSSARY_CATS.forEach(function (c) { GLOSSARY_CAT_MAP[c.id] = c; });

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
  var PROV_SHORT = { deepseek: "DeepSeek", local: "本地 Ollama" };
  var MODEL_LABELS = {
    "deepseek-flash": "deepseek-flash · V4.1-Flash（推荐）",
    "deepseek-v4-pro": "deepseek-v4-pro · V4-Pro（旗舰）"
  };
  var DEFAULT_DEEPSEEK_MODELS = ["deepseek-flash", "deepseek-v4-pro"];
  var FORM_KEYS = [
    "provider", "base_url", "model", "direct_deepseek",
    "receive_enabled", "send_enabled", "glossary", "show_original_on_hover",
    "receive_target_lang", "display_mode", "outgoing_mode", "send_target_lang",
    "separator", "trigger", "context_rounds", "keep_alive",
    "bubble_theme", "bubble_font_size"
  ];

  var state = {
    activeTab: "engine",
    provider: "deepseek",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-flash",
    direct_deepseek: true,
    receive_enabled: true,
    send_enabled: true,
    glossary: true,
    show_original_on_hover: true,
    receive_target_lang: "zh",
    display_mode: "bilingual",
    outgoing_mode: "bilingual",
    send_target_lang: "en",
    separator: "full",
    trigger: "double_space",
    context_rounds: 1,
    keep_alive: "60m",
    bubble_theme: "noir",
    bubble_font_size: 14,
    keySet: false,
    providersMeta: {},
    modelsByProvider: { deepseek: DEFAULT_DEEPSEEK_MODELS.slice(), local: [] },
    previewState: "normal",
    sandboxTarget: "",
    glossaryCat: "all",
    glossaryQuery: "",
    glossaryPage: 1,
    glossaryPages: 1,
    glossaryLoaded: false,
    clearKey: false,
    dirty: false,
    hydrated: false,
    liveEnabled: true,
    saved: null,
    lastServerData: null,
    sandboxHistory: []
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
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;" })[c];
    });
  }

  function copyText(text, label) {
    if (!text || text === "-") return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        toast("已复制" + (label || "内容"));
      }).catch(function () { toast("复制失败"); });
    } else {
      var ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); toast("已复制" + (label || "内容")); } catch (e) {}
      document.body.removeChild(ta);
    }
  }

  function switchTab(tab) {
    if (!TAB_META[tab]) return;
    state.activeTab = tab;
    document.querySelectorAll(".nav-item").forEach(function (b) {
      var on = b.dataset.tab === tab;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach(function (p) {
      p.classList.toggle("active", p.id === "panel-" + tab);
    });
    $("wh_title").textContent = TAB_META[tab].title;
    $("wh_desc").textContent = TAB_META[tab].desc;
    var scroll = document.querySelector(".content-scroll");
    if (scroll) scroll.scrollTop = 0;
    if (tab === "glossary" && !state.glossaryLoaded) loadGlossary(1);
  }

  function normalizeSeparator(sep) {
    if (!sep || sep === "pipe") return "full";
    return SEP_TEXT[sep] ? sep : "full";
  }

  function snapshotForm() {
    var snap = {};
    FORM_KEYS.forEach(function (k) { snap[k] = state[k]; });
    return snap;
  }

  function computeDirtyCount() {
    if (!state.saved) return 0;
    var n = 0;
    FORM_KEYS.forEach(function (k) {
      if (String(state[k]) !== String(state.saved[k])) n += 1;
    });
    var keyBox = $("api_key");
    var keyVal = keyBox ? keyBox.value.trim() : "";
    var masked = keyBox ? (keyBox.dataset.masked || "") : "";
    if (state.provider !== "local") {
      if ((state.clearKey && !keyVal) || (keyVal && keyVal !== masked)) n += 1;
    }
    return n;
  }

  function syncDirty() {
    var count = computeDirtyCount();
    state.dirty = count > 0;
    $("dirty_note").textContent = count > 0 ? ("有 " + count + " 项未保存的更改") : "当前配置已同步";
    $("save").classList.toggle("dirty", state.dirty);
    $("unsaved_bar").classList.toggle("show", state.dirty);
    $("sync_badge").textContent = state.dirty ? ("待保存 (" + count + ")") : "已同步";
    $("sync_badge").className = "pill " + (state.dirty ? "warn" : "ok");
  }

  function renderModelSelect() {
    var sel = $("model");
    var isLocal = state.provider === "local";
    var rawList = (state.modelsByProvider[state.provider] || []).slice();
    if (!isLocal && !rawList.length) rawList = DEFAULT_DEEPSEEK_MODELS.slice();
    if (state.model && rawList.indexOf(state.model) === -1) {
      rawList.unshift(state.model);
    }
    sel.innerHTML = "";
    if (!rawList.length) {
      var emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent = isLocal ? "未检测到本地模型（请先启动 Ollama 并点右侧刷新）" : "请选择模型";
      sel.appendChild(emptyOpt);
    } else {
      rawList.forEach(function (m) {
        var opt = document.createElement("option");
        opt.value = m;
        opt.textContent = MODEL_LABELS[m] || m;
        sel.appendChild(opt);
      });
    }
    sel.value = state.model || (rawList[0] || "");
    if (!state.model && sel.value) state.model = sel.value;
  }

  function applyBubbleCss(el, theme, mode, sizePx) {
    var st = theme[mode] || theme.normal;
    el.style.backgroundColor = st.bg;
    el.style.color = st.fg;
    el.style.border = st.bd;
    el.style.borderLeft = st.bl;
    el.style.borderRadius = st.r;
    el.style.padding = "4px 10px";
    el.style.textShadow = st.sh;
    el.style.fontWeight = mode === "pending" ? "400" : "500";
    el.style.fontSize = (mode === "pending" ? Math.max(12, sizePx - 1) : sizePx) + "px";
  }

  function renderPreview() {
    var theme = BUBBLE_STYLES[state.bubble_theme] || BUBBLE_STYLES.noir;
    var size = Number(state.bubble_font_size || 14);
    var recvMeta = LANG_META[state.receive_target_lang] || LANG_META.zh;
    var sendMeta = LANG_META[state.send_target_lang] || LANG_META.en;

    // Dock Top Bar bubble
    var el = $("preview_bubble");
    $("preview_native_bubble").textContent = recvMeta.recvNativeBubble;
    applyBubbleCss(el, theme, state.previewState, size);
    el.textContent = state.previewState === "pending" ? "···"
      : (state.previewState === "failed" ? "翻译失败" : recvMeta.recvBubble);
    $("preview_theme_tag").textContent = theme.name + " · " + size + "px";

    // Appearance tab 3-state matrix
    applyBubbleCss($("tri_normal"), theme, "normal", size);
    applyBubbleCss($("tri_pending"), theme, "pending", size);
    applyBubbleCss($("tri_failed"), theme, "failed", size);

    // Chat window preview
    var sep = SEP_TEXT[state.separator] || " ｜ ";
    var isReplace = state.display_mode === "replace";
    $("preview_recv_tag").textContent = (isReplace ? "只显示译文" : "双语") + " · " + recvMeta.code;
    $("preview_chat").textContent = isReplace
      ? recvMeta.recvChat
      : (recvMeta.recvNativeChat + sep + recvMeta.recvChat);
    $("preview_hover_hint").textContent = "悬停原文：" + recvMeta.recvNativeChat;
    $("preview_hover_hint").classList.toggle("hidden", !(isReplace && state.show_original_on_hover));

    // Outgoing input preview
    $("preview_trig_tag").textContent = (state.trigger === "triple_space" ? "空格 ×3" : "空格 ×2") + " · " + sendMeta.code;
    $("preview_out_tag").textContent = state.outgoing_mode === "bilingual"
      ? ("双语对照 · " + sendMeta.short) : ("只发" + sendMeta.name);
    $("preview_send").textContent = state.outgoing_mode === "bilingual"
      ? (sendMeta.sendSrc + sep + sendMeta.sendDst)
      : sendMeta.sendDst;

    // Right dock active summary
    $("sum_engine").textContent = (PROV_SHORT[state.provider] || state.provider) + (state.model ? (" · " + state.model) : "");
    var isLocal = state.provider === "local";
    var sumKey = $("sum_key");
    sumKey.textContent = isLocal ? "离线模式" : (state.keySet ? "Key 已配" : "缺 Key");
    sumKey.className = "pill " + (isLocal ? "ok" : (state.keySet ? "ok" : "bad"));

    var ioText = (state.receive_enabled ? ("收" + recvMeta.short) : "收关")
      + " · " + (state.send_enabled ? ("发" + sendMeta.short) : "发关");
    var sumIo = $("sum_io");
    sumIo.textContent = ioText;
    sumIo.className = "sum-v " + (state.receive_enabled || state.send_enabled ? "ok" : "warn");

    $("sum_ctx").textContent = state.context_rounds + " 轮 · " + (state.glossary ? "术语开" : "术语关");
  }

  function setSegActive(containerId, val) {
    var box = $(containerId);
    if (!box) return;
    box.querySelectorAll("button").forEach(function (b) {
      b.classList.toggle("active", String(b.dataset.val) === String(val));
    });
  }

  function renderControls() {
    var isLocal = state.provider === "local";
    document.querySelectorAll(".prov-btn").forEach(function (b) {
      b.classList.toggle("active", b.dataset.prov === state.provider);
    });
    $("base_url").value = state.base_url || "";
    $("base_url").readOnly = !isLocal;
    $("btn_models").classList.toggle("hidden", !isLocal);
    $("model_section_sub").textContent = isLocal
      ? "下拉选择本机 Ollama 已安装模型，可点右侧「刷新模型」同步"
      : "DeepSeek 官方现役模型可直接下拉选择";
    renderModelSelect();
    // 本地模式完全隐藏 API Key 与 DeepSeek 直连开关
    $("key_section").classList.toggle("hidden", isLocal);
    $("direct_deepseek_field").classList.toggle("hidden", isLocal);
    $("keep_alive_field").classList.toggle("hidden", !isLocal);

    ["direct_deepseek", "receive_enabled", "send_enabled", "glossary", "show_original_on_hover"].forEach(function (k) {
      var row = document.querySelector('[data-toggle="' + k + '"]');
      if (row) row.classList.toggle("on", !!state[k]);
    });

    var recvMeta = LANG_META[state.receive_target_lang] || LANG_META.zh;
    var sendMeta = LANG_META[state.send_target_lang] || LANG_META.en;
    $("t_recv_title").textContent = "接收翻译（任意语言 → " + recvMeta.name + "）";
    $("t_send_title").textContent = "发送翻译（任意语言 → " + sendMeta.name + "）";
    $("disp_opt_replace").textContent = "只显示" + recvMeta.short;
    $("out_opt_bi").textContent = "双语对照";
    $("out_opt_only").textContent = "只发" + sendMeta.name;

    setSegActive("receive_target_seg", state.receive_target_lang);
    setSegActive("display_mode_seg", state.display_mode);
    setSegActive("send_target_seg", state.send_target_lang);
    setSegActive("outgoing_mode_seg", state.outgoing_mode);
    setSegActive("separator_grid", state.separator);
    setSegActive("trigger_seg", state.trigger);
    setSegActive("context_rounds_seg", state.context_rounds);
    setSegActive("keep_alive_seg", state.keep_alive);

    document.querySelectorAll(".swatch").forEach(function (b) {
      b.classList.toggle("active", b.dataset.btheme === state.bubble_theme);
    });
    document.querySelectorAll("#size_seg button").forEach(function (b) {
      b.classList.toggle("active", Number(b.dataset.size) === Number(state.bubble_font_size));
    });

    $("nav_key_alert").classList.toggle("hidden", isLocal || state.keySet);
    renderPreview();
  }

  function formatClock(d) {
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
  }

  function buildDiagnosticsText(data) {
    var d = (data && data.diagnostics) || {};
    var res = (data && data.resource) || {};
    var stats = d.stats || res.stats || {};
    var lat = d.latencyMs || res.latencyMs || {};
    var reqs = stats.requests || 0;
    var hits = stats.cache_hits || 0;
    var errs = stats.errors || 0;
    var hitPct = reqs ? Math.round(hits * 100 / reqs) : 0;
    var bridgeVer = d.bridgeVersion || "-";
    var modLine = "未检测到游戏端连接";
    if (d.modVersion) {
      modLine = (d.modConnected ? "已连接" : "最近连接过")
        + " (v" + d.modVersion + (d.versionMatch === false ? " · 版本不一致" : " · 版本一致") + ")";
    }
    var portLine = String(d.port || (location.port || 8791));
    if (d.portAutoSwitched && d.configuredPort) {
      portLine += " (原 " + d.configuredPort + " 被占用，已自动切换)";
    }
    var keyLine = d.keyStatus || (data && data.provider === "local" ? "无需密钥（本地 Ollama）"
      : (data && data.keySet ? "已配置" : "未配置"));
    var rm = LANG_META[(data && data.receive_target_lang) || "zh"] || LANG_META.zh;
    var sm = LANG_META[(data && data.send_target_lang) || "en"] || LANG_META.en;
    var issues = Array.isArray(d.issues) ? d.issues : [];
    var issueSummary = issues.length ? issues.join("；") : "无（当前状态正常）";
    var isLocal = data && data.provider === "local";
    var be = (data && data.backend) || {};
    var backendLine = d.backendStatus || (isLocal
      ? (be.modelLoaded ? (be.processor || (be.vramPercent + "% GPU")) : (be.reachable === false ? "Ollama 未启动或无法连接" : "尚未载入显存"))
      : "云端（不占本机显存）");
    var lines = [
      "=== 通译（Tongyi）诊断信息 ===",
      "发现的问题: " + issueSummary,
      "桥版本: v" + bridgeVer,
      "游戏端 Mod: " + modLine,
      "监听端口: " + portLine,
      "翻译来源: " + ((data && data.providerLabel) || (data && data.provider) || "-")
        + " (" + ((data && data.provider) || "-") + ")",
      "当前模型: " + ((data && data.model) || "-"),
      "API Key 状态: " + keyLine,
      "本地显存/Ollama: " + backendLine,
      "DeepSeek 直连: " + (d.directDeepseek === false ? "关闭（跟随系统代理）" : "开启（绕过系统代理）"),
      "系统代理: " + (d.systemProxy || "未检测到"),
      "收/发设置: 收→" + rm.name + "(" + (data && data.receive_enabled === false ? "关" : "开") + ")"
        + " · 发→" + sm.name + "(" + (data && data.send_enabled === false ? "关" : "开") + ")"
        + " · 上下文 " + (data ? data.context_rounds : 1) + " 轮",
      "统计与延迟: 请求 " + reqs + " / 缓存命中 " + hits + " (" + hitPct + "%) / 失败 " + errs
        + " | 收 " + (lat["en->zh"] ? (lat["en->zh"] + " ms") : "-")
        + " · 发 " + (lat["zh->en"] ? (lat["zh->en"] + " ms") : "-"),
      "最近报错: " + (d.lastError || "无"),
      "用户配置: " + (d.settingsFile || res.settingsFile || "-"),
      "启动器日志: " + (d.logFile || "-")
    ];
    return lines.join("\n");
  }

  // 实时遥测更新：只刷新在线状态、延迟、缓存、术语库与运行环境，绝不覆盖用户未保存的表单编辑
  function applyTelemetry(data) {
    if (!data) return;
    state.lastServerData = data;
    var diag = data.diagnostics || {};
    if (diag.bridgeVersion) {
      $("brand_ver").textContent = "v" + diag.bridgeVersion;
    }
    $("bridge_dot").className = "sdot ok";
    $("bridge_pill").textContent = "翻译桥在线";
    var activeProv = data.provider === "local" ? "local" : "deepseek";
    $("bridge_active").textContent = (PROV_SHORT[activeProv] || data.providerLabel || activeProv)
      + " · " + (data.model || "未设模型");

    var modEl = $("bridge_mod");
    var banner = $("ver_mismatch_banner");
    if (diag.modVersion && diag.versionMatch === false) {
      modEl.textContent = "Mod v" + diag.modVersion + " ≠ 桥 v" + diag.bridgeVersion;
      modEl.className = "bridge-mod warn";
      $("ver_mismatch_text").textContent =
        "检测到版本不一致：游戏内 Mod 为 v" + diag.modVersion
        + "，当前翻译桥为 v" + diag.bridgeVersion
        + "。请同时更新安装包里的 tongyi-pak01_dir.vpk 与 tongyi_launch 目录。";
      banner.classList.remove("hidden");
    } else if (diag.modConnected) {
      modEl.textContent = "游戏端已连 · Mod v" + (diag.modVersion || "?");
      modEl.className = "bridge-mod ok";
      banner.classList.add("hidden");
    } else if (diag.modVersion) {
      modEl.textContent = "游戏端离线 · 上次 Mod v" + diag.modVersion;
      modEl.className = "bridge-mod";
      banner.classList.add("hidden");
    } else {
      modEl.textContent = "等待游戏端连接";
      modEl.className = "bridge-mod";
      banner.classList.add("hidden");
    }

    var res = data.resource || {};
    var stats = res.stats || {};
    var lat = res.latencyMs || {};
    var reqs = stats.requests || 0;
    var hits = stats.cache_hits || 0;
    var hitPct = reqs ? Math.round(hits * 100 / reqs) : 0;

    var latInStr = lat["en->zh"] ? (lat["en->zh"] + " ms") : "-";
    var latOutStr = lat["zh->en"] ? (lat["zh->en"] + " ms") : "-";
    $("m_latin").textContent = latInStr;
    $("m_latout").textContent = latOutStr;
    $("m_cache").textContent = reqs ? (hitPct + "%") : "0%";

    $("kpi_latin").textContent = latInStr;
    $("kpi_latout").textContent = latOutStr;
    $("kpi_cache").textContent = reqs ? (hitPct + "% (" + hits + "/" + reqs + ")") : "0%";
    $("kpi_cache_bar").style.width = hitPct + "%";

    var g = res.glossary || {};
    var termCount = g.terms || 0;
    var phraseCount = (g.phrases || 0) + (g.phrasesZh || 0);
    if (termCount) {
      $("glossary_badge").textContent = "已加载术语 " + termCount + " · 短语 " + phraseCount;
      $("glossary_pill").textContent = termCount + " 词条";
      $("kpi_terms").textContent = String(termCount);
      $("kpi_phrases").textContent = "短语库 " + phraseCount + " 条";
    }

    var isLocal = data.provider === "local";
    var issuesEl = $("s_issues");
    var diagIssues = Array.isArray(diag.issues) ? diag.issues : [];
    if (!diagIssues.length) {
      issuesEl.innerHTML = '<span class="pill ok">未发现异常</span>';
    } else {
      issuesEl.innerHTML = '<span style="color:var(--warn)">' + escHtml(diagIssues.join("；")) + "</span>";
    }
    var verEl = $("s_version");
    if (diag.modVersion && diag.versionMatch === false) {
      verEl.innerHTML = '<span class="pill warn">桥 v' + escHtml(diag.bridgeVersion)
        + ' ≠ Mod v' + escHtml(diag.modVersion) + '（请同步更新）</span>';
    } else if (diag.modConnected) {
      verEl.innerHTML = '<span class="pill ok">桥 v' + escHtml(diag.bridgeVersion || "-")
        + ' · Mod v' + escHtml(diag.modVersion || "-") + '（一致）</span>';
    } else {
      verEl.textContent = "桥 v" + (diag.bridgeVersion || "-") + " · 等待游戏端连接";
    }
    var portNum = diag.port || location.port || "8791";
    $("s_port").textContent = diag.portAutoSwitched
      ? (portNum + "（原 " + diag.configuredPort + " 被占用，已自动切换）")
      : String(portNum);
    var dkEl = $("s_diag_key");
    var keyStatus = diag.keyStatus || (isLocal ? "无需密钥（本地 Ollama）" : (data.keySet ? "已配置" : "未配置"));
    dkEl.innerHTML = '<span class="pill ' + (isLocal || data.keySet ? "ok" : "bad") + '">'
      + escHtml(keyStatus) + "</span>";
    $("s_net").textContent = (isLocal ? "本机回环" : (diag.directDeepseek === false ? "跟随系统代理" : "DeepSeek 直连已开"))
      + " · 系统代理：" + (diag.systemProxy || "未检测到");
    var errEl = $("s_last_err");
    if (diag.lastError) {
      errEl.innerHTML = '<span style="color:var(--warn)">' + escHtml(diag.lastError) + "</span>";
    } else {
      errEl.textContent = "无";
    }

    $("s_provider").textContent = (data.providerLabel || data.provider || "-") + " (" + (data.provider || "-") + ")";
    $("s_model").textContent = data.model || "-";
    var sepStr = SEP_TEXT[data.separator] || " ｜ ";
    var rm = LANG_META[data.receive_target_lang || "zh"] || LANG_META.zh;
    var sm = LANG_META[data.send_target_lang || "en"] || LANG_META.en;
    $("kpi_latin_sub").textContent = "任意语言 → " + rm.name;
    $("kpi_latout_sub").textContent = "任意语言 → " + sm.name;
    $("s_format").textContent = "收→" + rm.name + " · 发→" + sm.name
      + ((data.outgoing_mode || "bilingual") === "bilingual"
        ? ("（双语：" + sepStr.trim() + "）") : "（仅译文）");
    var be = data.backend || {};
    $("s_vram").textContent = isLocal
      ? (be.modelLoaded ? (be.processor || (be.vramPercent + "% GPU")) : (be.reachable === false ? "Ollama 未启动" : "尚未载入显存"))
      : "云端（不占本机显存）";
    $("s_file").textContent = res.settingsFile || "-";
    $("s_cfg").textContent = res.configFile || "-";
    $("s_log").textContent = diag.logFile || "-";

    $("diag_live_time").textContent = formatClock(new Date());
    $("diag_live_pulse").className = "live-pulse" + (state.liveEnabled ? "" : " paused");
  }

  function fill(data) {
    if (!data || !data.ok || typeof data.glossary !== "boolean") {
      throw new Error("未能读取当前配置");
    }
    state.lastServerData = data;

    state.provider = data.provider === "local" ? "local" : "deepseek";
    state.providersMeta = data.providers || {};
    var meta = state.providersMeta[state.provider] || {};
    state.base_url = data.base_url || (data.resource && data.resource.baseUrl) || meta.base_url || "";
    state.model = data.model || (meta.models && meta.models[0]) || "deepseek-flash";
    state.direct_deepseek = data.direct_deepseek !== false;
    state.receive_enabled = data.receive_enabled !== false;
    state.send_enabled = data.send_enabled !== false;
    state.glossary = data.glossary !== false;
    state.show_original_on_hover = data.show_original_on_hover !== false;
    state.receive_target_lang = LANG_META[data.receive_target_lang] ? data.receive_target_lang : "zh";
    state.display_mode = data.display_mode || "bilingual";
    state.outgoing_mode = data.outgoing_mode || "bilingual";
    state.send_target_lang = LANG_META[data.send_target_lang] ? data.send_target_lang : "en";
    state.separator = normalizeSeparator(data.separator);
    state.trigger = data.trigger || "double_space";
    state.context_rounds = (data.context_rounds === 0 || data.context_rounds) ? Number(data.context_rounds) : 1;
    state.keep_alive = data.keep_alive || "60m";
    state.bubble_theme = data.bubble_theme || "noir";
    state.bubble_font_size = Number(data.bubble_font_size || 14);
    state.keySet = !!data.keySet;
    state.clearKey = false;

    var dsModels = ((state.providersMeta.deepseek || {}).models || DEFAULT_DEEPSEEK_MODELS).slice();
    state.modelsByProvider.deepseek = dsModels.length ? dsModels : DEFAULT_DEEPSEEK_MODELS.slice();
    if (state.provider === "local") {
      state.modelsByProvider.local = (data.models || []).slice();
    }

    var masked = data.api_key || "";
    $("api_key").value = masked;
    $("api_key").dataset.masked = masked;

    var keyTag = $("s_key");
    keyTag.textContent = state.keySet ? "已配置" : "未配置";
    keyTag.className = "pill " + (state.keySet ? "ok" : "bad");

    applyTelemetry(data);
    renderControls();
    state.saved = snapshotForm();
    syncDirty();
    state.hydrated = true;
    document.querySelectorAll(".tab-panel[inert]").forEach(function (panel) {
      panel.removeAttribute("inert");
    });
    $("save").disabled = false;
  }

  function reload() {
    return api("/api/v1/settings").then(fill).catch(function (e) {
      $("bridge_dot").className = "sdot bad";
      $("bridge_pill").textContent = "翻译桥离线";
      $("bridge_active").textContent = "无法连接 " + (location.host || "localhost:8791");
      $("diag_live_pulse").className = "live-pulse offline";
      toast("连不上翻译桥：" + e);
    });
  }

  function pollTelemetry() {
    if (!state.liveEnabled || document.hidden) return;
    api("/api/v1/settings").then(function (data) {
      if (!state.hydrated) { fill(data); return; }
      applyTelemetry(data);
    }).catch(function () {
      $("bridge_dot").className = "sdot bad";
      $("bridge_pill").textContent = "翻译桥离线";
      $("bridge_active").textContent = "无法连接 " + (location.host || "localhost:8791");
      $("diag_live_pulse").className = "live-pulse offline";
    });
  }

  function fetchModelsFor(prov) {
    var btn = $("btn_models");
    var oldHtml = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "刷新中…";
    api("/api/v1/models?d=" + encodeURIComponent(JSON.stringify({ provider: prov }))).then(function (r) {
      btn.disabled = false;
      btn.innerHTML = oldHtml;
      if (!r || !r.ok) { toast("刷新本地模型失败"); return; }
      var list = r.models || [];
      state.modelsByProvider[prov] = list;
      if (list.length && list.indexOf(state.model) === -1) {
        state.model = list[0];
      }
      renderModelSelect();
      renderPreview();
      syncDirty();
      toast(list.length ? ("已拉取 " + list.length + " 个本地模型") : "未检测到已安装的 Ollama 模型");
    }).catch(function () {
      btn.disabled = false;
      btn.innerHTML = oldHtml;
      toast("刷新模型请求失败");
    });
  }

  function saveSettings() {
    // 首次获取配置前，表单只有占位值。Ctrl+S 也不能将它们写回用户设置。
    if (!state.hydrated) {
      toast("请等当前配置读取完成后再保存");
      return;
    }
    var payload = {
      provider: state.provider,
      base_url: $("base_url").value.trim(),
      model: $("model").value.trim(),
      direct_deepseek: state.direct_deepseek,
      receive_enabled: state.receive_enabled,
      send_enabled: state.send_enabled,
      glossary: state.glossary,
      show_original_on_hover: state.show_original_on_hover,
      receive_target_lang: state.receive_target_lang,
      display_mode: state.display_mode,
      outgoing_mode: state.outgoing_mode,
      send_target_lang: state.send_target_lang,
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
  }

  function renderSandboxHistory() {
    var box = $("sandbox_history");
    if (!state.sandboxHistory.length) return;
    box.innerHTML = "";
    state.sandboxHistory.forEach(function (item) {
      var row = document.createElement("div");
      row.className = "hist-item";
      row.innerHTML =
        '<div style="min-width:0;flex:1">'
        + '<div class="hist-src">' + escHtml(item.src) + "</div>"
        + '<div class="hist-dst">' + escHtml(item.dst) + "</div>"
        + "</div>"
        + '<span class="pill ok mono" style="flex-shrink:0">' + escHtml(item.ms) + " ms</span>";
      row.onclick = function () {
        $("test_input").value = item.src;
        runSandboxTest();
      };
      box.appendChild(row);
    });
  }

  function loadGlossary(page) {
    state.glossaryPage = Math.max(1, page || 1);
    var url = "/api/v1/glossary?cat=" + encodeURIComponent(state.glossaryCat)
      + "&q=" + encodeURIComponent(state.glossaryQuery)
      + "&page=" + state.glossaryPage + "&page_size=40";
    api(url).then(function (r) {
      if (!r || !r.ok) {
        $("glossary_body").innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--bad);padding:24px">加载术语词库失败</td></tr>';
        return;
      }
      state.glossaryLoaded = true;
      state.glossaryPage = r.page || 1;
      state.glossaryPages = r.pages || 1;
      var meta = r.meta || {};
      $("glossary_meta").textContent = (meta.build_id ? "Deadlock Build " + meta.build_id + " · " : "")
        + (meta.generated_at ? "提取于 " + meta.generated_at + " · " : "")
        + "共 " + (r.counts && r.counts.all || r.total) + " 条";

      // Render category chips with counts
      var catBar = $("glossary_cats");
      catBar.innerHTML = "";
      GLOSSARY_CATS.forEach(function (c) {
        var cnt = (r.counts && r.counts[c.id]) || 0;
        var b = document.createElement("button");
        b.type = "button";
        b.className = "cat-chip" + (state.glossaryCat === c.id ? " active" : "");
        b.innerHTML = escHtml(c.label) + " <em>" + cnt + "</em>";
        b.onclick = function () {
          state.glossaryCat = c.id;
          loadGlossary(1);
        };
        catBar.appendChild(b);
      });

      // Render rows
      var tbody = $("glossary_body");
      var items = r.items || [];
      if (!items.length) {
        tbody.innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--text-muted);padding:28px">没有找到匹配的术语或短语，换个关键词试试</td></tr>';
      } else {
        tbody.innerHTML = items.map(function (it) {
          var metaCat = GLOSSARY_CAT_MAP[it.cat] || { label: it.cat, cls: "" };
          var aliasHtml = (it.aliases && it.aliases.length)
            ? '<div class="g-aliases">' + it.aliases.map(function (a) {
                return '<span class="alias-tag">' + escHtml(a) + "</span>";
              }).join("") + "</div>" : "";
          return "<tr>"
            + '<td class="g-en">' + escHtml(it.en) + "</td>"
            + '<td><div class="g-zh">' + escHtml(it.zh) + "</div>" + aliasHtml + "</td>"
            + '<td><span class="pill ' + metaCat.cls + '" style="font-size:10.5px;padding:1px 7px">' + escHtml(metaCat.label) + "</span></td>"
            + '<td><div class="g-ops">'
            + '<button type="button" class="btn sm ghost g-try" data-src="' + escHtml(it.example || it.en) + '">试翻</button>'
            + '<button type="button" class="btn sm ghost g-cp" data-src="' + escHtml(it.en + " = " + it.zh) + '">复制</button>'
            + "</div></td>"
            + "</tr>";
        }).join("");
        tbody.querySelectorAll(".g-try").forEach(function (btn) {
          btn.onclick = function () {
            $("test_input").value = btn.dataset.src;
            switchTab("sandbox");
            runSandboxTest();
          };
        });
        tbody.querySelectorAll(".g-cp").forEach(function (btn) {
          btn.onclick = function () { copyText(btn.dataset.src, "术语"); };
        });
      }

      var from = items.length ? ((r.page - 1) * r.pageSize + 1) : 0;
      var to = items.length ? (from + items.length - 1) : 0;
      $("glossary_range").textContent = "显示 " + from + "–" + to + " / 共 " + r.total + " 条";
      $("glossary_page").textContent = r.page + " / " + r.pages;
      $("glossary_prev").disabled = r.page <= 1;
      $("glossary_next").disabled = r.page >= r.pages;
    }).catch(function (e) {
      $("glossary_body").innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--bad);padding:24px">请求术语词库失败：' + escHtml(e) + "</td></tr>";
    });
  }

  function runSandboxTest() {
    var text = $("test_input").value.trim() || "he is low, dive him";
    var box = $("s_test");
    box.innerHTML = '<div style="color:var(--text-muted);font-size:12.5px">正在试翻…</div>';
    var reqBody = { text: text, source: "auto" };
    if (state.sandboxTarget) reqBody.target = state.sandboxTarget;
    api("/api/v1/settings/test", reqBody).then(function (r) {
      if (r && r.ok) {
        var tgtCode = r.targetLanguage || "zh";
        var tm = LANG_META[tgtCode] || LANG_META.zh;
        var rawSrc = (r.detectedLanguage || "auto").toLowerCase();
        var srcTag = rawSrc === "latin" ? "欧语" : rawSrc.toUpperCase();
        var dir = srcTag + " → " + tm.name;
        var methodLabels = {cache: "命中缓存", direct: "本地直译", dictionary: "词典处理", model: "模型翻译", skipped: "跳过翻译"};
        var status = [methodLabels[r.method] || ""];
        if (r.glossaryEnabled === false) status.push("术语已关闭");
        if (r.skipped === "already_target_language") status.push("已是目标语种");
        if (r.skipped === "receive_disabled" || r.skipped === "send_disabled") status.push("翻译通道已关闭");
        var skipBadge = status.filter(Boolean).map(function (s) {
          return '<span class="pill">' + escHtml(s) + "</span>";
        }).join("");
        function termLine(label, items, style) {
          if (!items || !items.length) return "";
          return '<div class="term-tags"><span>' + label + '</span>' + items.map(function (t) {
            return '<span class="pill ' + style + '">' + escHtml(t) + "</span>";
          }).join("") + "</div>";
        }
        var terms = termLine("发给模型的术语", r.terms, "brass")
          + termLine("已预译并提示模型", r.locked, "brass")
          + termLine("指定保留的原词", r.kept, "")
          + termLine("译文中未找到的保留词", r.missingKept, "warn")
          + termLine("译文中出现", r.matchedTerms, "ok")
          + termLine("译文中未原样出现（可能是意译）", r.missingTerms, "warn");
        var back = r.back
          ? '<div class="test-back"><span>反向校验：' + escHtml(r.back) + '</span><span class="mono" style="color:var(--text-muted)">' + escHtml(r.backMs) + " ms</span></div>"
          : (r.backError ? '<div class="test-back">回译失败：' + escHtml(r.backError) + "</div>" : "");
        box.innerHTML =
          '<div class="test-head">'
          + '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
          + '<span class="pill brass">' + escHtml(dir) + "</span>"
          + skipBadge
          + '<span class="pill ok mono">' + escHtml(r.ms) + " ms</span>"
          + "</div>"
          + '<button type="button" id="btn_copy_test" class="btn sm ghost">复制译文</button>'
          + "</div>"
          + '<div class="test-dst">' + escHtml(r.translation) + "</div>"
          + back + terms;
        var cp = $("btn_copy_test");
        if (cp) cp.onclick = function () { copyText(r.translation, "译文"); };

        state.sandboxHistory.unshift({ src: text, dst: r.translation, ms: r.ms });
        if (state.sandboxHistory.length > 6) state.sandboxHistory.pop();
        renderSandboxHistory();
      } else {
        box.innerHTML = '<div style="color:var(--bad);font-weight:500">试翻失败：' + escHtml((r && r.error) || "未知错误") + "</div>"
          + (r && r.hint ? '<div style="color:var(--text-muted);margin-top:6px;font-size:12px">' + escHtml(r.hint) + "</div>" : "");
      }
    }).catch(function (e) {
      box.innerHTML = '<div style="color:var(--bad)">请求异常：' + escHtml(e) + "</div>";
    });
  }

  // ==================== Event Bindings ====================
  document.querySelectorAll(".nav-item").forEach(function (btn) {
    btn.onclick = function () { switchTab(btn.dataset.tab); };
  });
  document.querySelectorAll("[data-jump]").forEach(function (btn) {
    btn.onclick = function () { switchTab(btn.dataset.jump); };
  });

  document.querySelectorAll(".prov-btn").forEach(function (btn) {
    btn.onclick = function () {
      var next = btn.dataset.prov;
      if (next === state.provider) return;
      state.provider = next;
      var meta = state.providersMeta[next] || {};
      if (meta.base_url) state.base_url = meta.base_url;
      else state.base_url = next === "local" ? "http://localhost:11434/v1" : "https://api.deepseek.com/v1";
      var known = state.modelsByProvider[next] || [];
      if (known.length) {
        state.model = known[0];
      } else if (next === "local") {
        state.model = "";
        fetchModelsFor("local");
      } else {
        state.model = DEFAULT_DEEPSEEK_MODELS[0];
      }
      renderControls();
      syncDirty();
    };
  });

  document.querySelectorAll("[data-toggle]").forEach(function (row) {
    row.onclick = function () {
      var k = row.dataset.toggle;
      state[k] = !state[k];
      renderControls();
      syncDirty();
    };
  });

  function bindSeg(id, key, asNumber) {
    var box = $(id);
    if (!box) return;
    box.querySelectorAll("button").forEach(function (b) {
      b.onclick = function () {
        state[key] = asNumber ? Number(b.dataset.val) : b.dataset.val;
        renderControls();
        syncDirty();
      };
    });
  }
  bindSeg("receive_target_seg", "receive_target_lang", false);
  bindSeg("display_mode_seg", "display_mode", false);
  bindSeg("send_target_seg", "send_target_lang", false);
  bindSeg("outgoing_mode_seg", "outgoing_mode", false);
  bindSeg("separator_grid", "separator", false);
  bindSeg("trigger_seg", "trigger", false);
  bindSeg("context_rounds_seg", "context_rounds", true);
  bindSeg("keep_alive_seg", "keep_alive", false);

  $("glossary_pill").onclick = function (e) {
    e.stopPropagation();
    switchTab("glossary");
  };
  var gSearchTimer = null;
  $("glossary_q").oninput = function () {
    state.glossaryQuery = this.value.trim();
    $("glossary_clear").classList.toggle("hidden", !state.glossaryQuery);
    if (gSearchTimer) clearTimeout(gSearchTimer);
    gSearchTimer = setTimeout(function () { loadGlossary(1); }, 180);
  };
  $("glossary_clear").onclick = function () {
    $("glossary_q").value = "";
    state.glossaryQuery = "";
    this.classList.add("hidden");
    loadGlossary(1);
  };
  $("glossary_reload").onclick = function () { loadGlossary(state.glossaryPage); };
  $("glossary_prev").onclick = function () { if (state.glossaryPage > 1) loadGlossary(state.glossaryPage - 1); };
  $("glossary_next").onclick = function () { if (state.glossaryPage < state.glossaryPages) loadGlossary(state.glossaryPage + 1); };

  $("sandbox_target_seg").querySelectorAll("button").forEach(function (b) {
    b.onclick = function () {
      state.sandboxTarget = b.dataset.val;
      setSegActive("sandbox_target_seg", state.sandboxTarget);
    };
  });

  $("base_url").oninput = function () { state.base_url = this.value.trim(); syncDirty(); };
  $("model").onchange = function () { state.model = this.value.trim(); renderPreview(); syncDirty(); };
  $("api_key").oninput = function () { state.clearKey = false; syncDirty(); };

  document.querySelectorAll(".swatch").forEach(function (b) {
    b.onclick = function () {
      state.bubble_theme = b.dataset.btheme;
      renderControls();
      syncDirty();
    };
  });
  document.querySelectorAll("#size_seg button").forEach(function (b) {
    b.onclick = function () {
      state.bubble_font_size = Number(b.dataset.size);
      renderControls();
      syncDirty();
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
    syncDirty();
    toast("已标记清空 API Key，点击「保存并热生效」生效");
  };
  $("btn_models").onclick = function () { fetchModelsFor(state.provider); };
  $("btn_reload").onclick = function () { reload().then(function () { toast("已刷新最新桥状态"); }); };
  $("btn_live_toggle").onclick = function () {
    state.liveEnabled = !state.liveEnabled;
    this.textContent = state.liveEnabled ? "暂停实时" : "恢复实时";
    $("diag_live_label").textContent = state.liveEnabled
      ? "LIVE · 每 5 秒实时更新遥测（不影响未保存的表单修改）"
      : "已暂停自动刷新 · 点击右侧恢复实时监控";
    $("diag_live_pulse").className = "live-pulse" + (state.liveEnabled ? "" : " paused");
    if (state.liveEnabled) pollTelemetry();
  };
  $("save").onclick = saveSettings;
  $("save_float").onclick = saveSettings;
  $("btn_discard").onclick = function () {
    if (state.lastServerData) {
      fill(state.lastServerData);
      toast("已放弃未保存更改");
    } else {
      reload();
    }
  };

  $("btn_copy_diag").onclick = function () {
    api("/api/v1/settings").then(function (data) {
      applyTelemetry(data);
      copyText(buildDiagnosticsText(data), "诊断信息（不含密钥明文）");
    }).catch(function () {
      if (state.lastServerData) {
        copyText(buildDiagnosticsText(state.lastServerData), "诊断信息（不含密钥明文）");
      } else {
        toast("无法获取最新诊断信息：翻译桥未响应");
      }
    });
  };
  document.querySelectorAll("[data-copy]").forEach(function (btn) {
    btn.onclick = function () {
      var target = $(btn.dataset.copy);
      if (target) copyText(target.textContent.trim(), "路径");
    };
  });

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

  document.querySelectorAll(".sample-btn").forEach(function (b) {
    b.onclick = function () {
      $("test_input").value = b.dataset.text;
      runSandboxTest();
    };
  });
  $("test").onclick = runSandboxTest;
  $("test_input").onkeydown = function (e) {
    if (e.key === "Enter") { e.preventDefault(); runSandboxTest(); }
  };

  // Global keyboard shortcuts: Ctrl+S to save, 1-5 to switch tabs when not typing
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveSettings();
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var tag = (document.activeElement && document.activeElement.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") return;
    var idx = Number(e.key) - 1;
    if (idx >= 0 && idx < TAB_ORDER.length) switchTab(TAB_ORDER[idx]);
  });

  reload();
  var telemetryTick = 0;
  setInterval(function () {
    telemetryTick += 1;
    // 仅在「状态与诊断」页保持 5s 刷新，其余标签 10s 刷新，降低副屏浏览器后台开销
    if (state.activeTab !== "system" && (telemetryTick % 2) === 1) return;
    pollTelemetry();
  }, 5000);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && state.liveEnabled) pollTelemetry();
  });
})();
</script>
</body>
</html>
"""
