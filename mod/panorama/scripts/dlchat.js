// dlchat.js — 通译（Tongyi）：Deadlock 聊天实时翻译（游戏内 Panorama 运行时）
// ===========================================================================
// 这个文件同时被两个布局加载：
//   · panorama/layout/chat.xml                    -> 聊天输入框 + 展开的聊天列表
//   · panorama/layout/citadel_hud_top_bar_chat.xml -> 对局中头顶的聊天气泡
// 每个布局各自实例化一份脚本上下文，脚本按"当前上下文里有什么"自适应干活：
//   有 #ChatInput     -> 中文转英文（打中文，连按两下空格，输入框自动变成中英对照）
//   有 #Messages      -> 头顶气泡：英文进，中文出
//   有 #ChatMessages  -> 展开列表：英文进，中文出
//
// 与本地 Python 桥（默认 localhost:8791）的通信
// ---------------------------------------------------------------------------
// Deadlock 移除了 $.AsyncWebRequest（函数还在，但一调用就同步抛
// "AsyncWebRequest has been removed"），运行时 $.CreatePanel("HTML") 也拿不到可用的
// HTML 面板。2026-10 的引擎还会将 HTTP SetURL 改成 about:blank。
// 当前使用 Image 的本机 HTTP 请求：PNG 宽高各携带一字节，等布局就绪后回读，
// 整帧检查长度、CRC 和请求 id。固定图片池复用，业务请求仍用串行队列。
// 旧引擎的直接 HTTP API 与标题通道保留兼容。
// ===========================================================================

(function () {
	"use strict";

	// ---------------------------------------------------------------- 配置
	var BRIDGE_HOST = "localhost";
	var BRIDGE_PORTS = [8791, 8792, 8793];
	var BRIDGE_PORT = BRIDGE_PORTS[0];
	var BRIDGE_BASE = "http://" + BRIDGE_HOST + ":" + BRIDGE_PORT;
	var TITLE_PREFIX = "LCT";          // 与桥页面约定：title = LCT<id><json>
	var MOD_VERSION = "0.4.5";
	var MOD_TAG = "tongyi-mod/" + MOD_VERSION;
	var BATCH_MAX = 4;                 // 团战刷屏合并批量并发上限
	var BATCH_TEXT_LIMIT = 600;        // 单批原文字符上限（防 URL 过长）

	function settingsUrl() {
		return "http://localhost:" + BRIDGE_PORT + "/settings";
	}

	var TITLE_POLL_SECONDS = 0.15;     // title 轮询间隔
	var REQUEST_TIMEOUT = 30;          // 单请求超时（秒）
	var FIRST_TIMEOUT = 30;            // 首次请求：网页引擎初始化可能很慢，给足时间
	var HEALTH_INTERVAL = 45;          // 聊天窗增量心跳间隔（秒，配合 rev 仅 ~54B）
	var QUIET_HEALTH_INTERVAL = 120;   // 头顶气泡静默心跳间隔（秒，错峰不抢主线程）
	var RECONNECT_INTERVAL = 25;       // 断线重连探测间隔（秒）
	var ROW_SCAN_SECONDS = 0.25;       // 聊天行扫描间隔（兼顾响应与帧生成稳定性）
	var INPUT_SCAN_SECONDS = 0.25;     // 输入框兜底扫描间隔（打字另有事件钩子即时响应）
	var IMAGE_POOL_SIZE = 16;          // 单上下文数据槽上限（3 实例合计 51 面板，避免 195 面板重排）
	var IMAGE_WAVE_SIZE = 8;           // 单小波最高 SetImage 并发数（防单帧纹理上传尖峰）
	var IMAGE_WAVE_DELAY = 0.02;       // 小波间隔（秒）
	var IMAGE_POLL_SECONDS = 0.03;     // 单一共享轮询器周期（~33Hz，空闲时自动停表）
	var STATUS_HOLD_SECONDS = 5;       // 状态提示停留（秒）
	var SENT_MEMORY_SECONDS = 45;      // 记住自己刚发出去的英文，别把它又翻回中文
	// 同一行翻译失败后最多自动重试几次（桥不通时避免同一句反复占队列）
	var MAX_ROW_RETRY = 2;
	// ---- 别人发来的消息（英→中）的"翻译中"提示 --------------------------------
	// 为什么需要：这条路上中位延迟 1.2 秒（见 dlchat/bridge/server.py 里的实测），
	// 屏幕上一次来几条还要串行排队 —— 玩家看到的就是"英文气泡静静挂在那儿，
	// 一两秒后中文突然冒出来"，没有任何反馈。打字那一路（中→英，169ms）一直有
	// "翻译中…"提示，这条没有，体验上是明显的不对称。
	//
	// 参数取值理由：
	//   · 延迟 0.4 秒才显示：缓存命中是 0ms（桥启动时还预热了词典整句），
	//     无脑显示会让快的那一批闪一下。0.4 秒既能盖住"慢"的观感，又不会闪。
	//   · 失败提示停 6 秒：比状态行（5 秒）略长，因为它就在那条消息上，看得见。
	//   · 占位文字用 "···"：不带会动的动画（Panorama 的动画不一定生效），
	//     中文/英文都读得通。
	var PENDING_SHOW_DELAY = 0.4;      // 超过这么久还没译文才显示"翻译中"
	var PENDING_TEXT = "···";          // 占位文字
	var FAIL_SHOW_SECONDS = 6;         // "翻译失败"停留时长（之后恢复正常外观）
	var PENDING_SWEEP_MAX = 12;        // 每轮最多处理几行（屏幕上也放不下更多）
	var PENDING_SETTLE_BUMP = 5;       // 比请求超时多留几秒才判"卡死"
	// 首次扫到一个聊天容器时，只处理最后几条：历史消息没必要一次翻一大堆
	// （串行队列，一次翻 10 条 = 十几秒的等待）
	var BOOTSTRAP_TAIL = 3;

	var TRIGGER = "   ";               // 触发转换：连按三下空格（设置里可切成两下）
	var CJK_RE = /[\u3400-\u9fbf\uf900-\ufaff\uff00-\uffef]/;
	var ASCII_LETTER_RE = /[A-Za-z]/;
	// 全球多语字面识别：日语假名、韩语谚文、俄语西里尔、希腊语、泰语、阿拉伯语、重音拉丁字母。
	// ⚠ 假名与谚文必须在纯汉字之前判断：含汉字的日文（如「中路助けて」）不能被误判成中文。
	var KANA_RE = /[\u3040-\u30ff\u31f0-\u31ff]/;
	var HANGUL_RE = /[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/;
	var CYRILLIC_RE = /[\u0400-\u04ff]/;
	var GREEK_RE = /[\u0370-\u03ff]/;
	var THAI_RE = /[\u0e00-\u0e7f]/;
	var ARABIC_RE = /[\u0600-\u06ff]/;
	var ACCENTED_LATIN_RE = /[\u00c0-\u024f\u1e00-\u1eff]/;
	// 任意包含可翻译文字的语种（拉丁/西里尔/希腊/阿拉伯/泰文/假名/汉字/谚文）
	var TRANSLATABLE_RE = /[A-Za-z\u00c0-\u024f\u1e00-\u1eff\u0370-\u03ff\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u3040-\u30ff\u31f0-\u31ff\u3400-\u9fbf\uf900-\ufaff\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/;
	// 通用游戏短缩写：输入框里敲完空格不误触发发送翻译
	var KEEP_SEND_RE = /^(?:gg|wp|ggwp|ez|gl|hf|glhf|afk|brb|mb|ns|nt|ok)$/i;
	var NORM_EQ_RE = /[\s.,!?;:'"`~()\[\]{}。，！？；：、“”‘’（）【】·…—\-]+/g;
	// 为什么留这条：Panorama 脚本没法直接看 console，出问题时只能靠"把日志推到桥"。
	// 但**每一条日志都是一次串行往返**（通道是单槽的：一次页面导航 + title 轮询），
	// 一条消息翻译成功能产生 2 条日志 ⇒ 3 条消息 ≈ 6 次导航，通道开销直接翻倍。
	// 所以默认关；联调时把它改成 true 再重新编译。
	var DEBUG = false;                 // 诊断日志推给桥（scripts/mod_log.py 可看）
	// 中→英失败的退避与重试预算（秒）。为什么必须有：
	// 失败时输入框里的中文**连同尾随空格**原样留着，而输入框每 0.1 秒扫一次 ——
	// 没有预算就是每 0.1 秒一个请求的死循环，还会一直占着 fast 通道把
	// 屏幕上的聊天行全堵住（接收路径的重试预算是 MAX_ROW_RETRY，发送路径以前没有）。
	var SEND_MAX_FAILS = 2;            // 同一句连续失败几次后停止自动重试
	var SEND_BACKOFF = [0, 2.0, 5.0];  // 第 n 次失败后的冷却秒数

	// ---------------------------------------------------------------- 小工具
	var tickCount = 0;

	function nowSeconds() {
		try { return Date.now() / 1000; } catch (e) { return tickCount * 0.1; }
	}

	// Panorama 没有 setInterval，只能自己用 $.Schedule 串起来
	function every(seconds, fn) {
		function tick() {
			tickCount += 1;
			try { fn(); } catch (e) { /* 面板被销毁等异常不该打断循环 */ }
			try { $.Schedule(seconds, tick); } catch (e) { /* 上下文没了就算了 */ }
		}
		try { $.Schedule(seconds, tick); } catch (e) {}
	}

	function isValid(p) {
		try { return !!p && (!p.IsValid || p.IsValid()); } catch (e) { return false; }
	}

	function childrenOf(p) {
		var out = [];
		if (!isValid(p)) return out;
		// 优先用引擎的 GetChildCount/GetChild：这是 Panorama 的正规接口。
		// `p.Children` 是老写法，新版本不一定给（给不到就永远扫不到任何聊天行 ——
		// 那种失败是静默的：不报错、也没请求）。
		try {
			if (typeof p.GetChildCount === "function" && typeof p.GetChild === "function") {
				var n = p.GetChildCount() || 0;
				for (var i = 0; i < n; i++) {
					var kid = p.GetChild(i);
					if (kid) out.push(kid);
				}
				if (out.length) return out;
			}
		} catch (e) {}
		try {
			var kids = p.Children || [];
			for (var j = 0; j < kids.length; j++) out.push(kids[j]);
		} catch (e) {}
		return out;
	}

	function hasClass(p, name) {
		if (!isValid(p)) return false;
		try { if (typeof p.HasClass === "function") return !!p.HasClass(name); } catch (e) {}
		try { if (typeof p.BHasClass === "function") return !!p.BHasClass(name); } catch (e) {}
		return false;
	}

	function setClass(p, name, on) {
		if (!isValid(p)) return;
		try {
			if (on && typeof p.AddClass === "function") { p.AddClass(name); return; }
			if (!on && typeof p.RemoveClass === "function") { p.RemoveClass(name); return; }
			if (typeof p.SetHasClass === "function") p.SetHasClass(name, !!on);
		} catch (e) {}
	}

	function enc(s) {
		try { return encodeURIComponent(s); } catch (e) { return escape(s); }
	}

	// 调一个"无参、可能不存在"的面板方法（ScrollToBottom / GetFirstChild 这类）。
	// Panorama 的新旧版本方法集不一样：typeof 判断 + try 兜底，缺了就当没这回事，
	// 绝不让一个缺失的可选 API 把整条翻译链路带崩。
	function call0(obj, name) {
		if (!isValid(obj)) return null;
		try {
			if (typeof obj[name] !== "function") return null;
			return obj[name]();
		} catch (e) { return null; }
	}

	// 按 id 找一个**直接子节点**（游戏给聊天行填内容时正文那格是 #MessageContents 的直接子节点；
	// 但 TestEntry 之类会再嵌一层，所以不能只看它）。
	function childById(parent, id) {
		if (!isValid(parent)) return null;
		var kids = childrenOf(parent);
		for (var i = 0; i < kids.length; i++) {
			var kid = "";
			try { kid = kids[i].id || ""; } catch (e) {}
			if (kid === id) return kids[i];
		}
		return null;
	}

	// 深度优先找第一个满足条件的面板
	function findDeep(p, pred, depth) {
		if (!isValid(p) || (depth || 0) > 8) return null;
		var kids = childrenOf(p);
		for (var i = 0; i < kids.length; i++) {
			var kid = kids[i];
			var t = null;
			try { t = kid.type; } catch (e) {}
			if (pred(kid, t)) return kid;
			var deeper = findDeep(kid, pred, (depth || 0) + 1);
			if (deeper) return deeper;
		}
		return null;
	}

	function findByClass(p, cls) {
		return findDeep(p, function (kid) { return hasClass(kid, cls); });
	}

	// 找一个子面板：先按 id（FindChildTraverse 是深度查找），找不到就找同名的类。
	function findChild(root, idOrClass, byClass) {
		if (!isValid(root)) return null;
		if (byClass) return findByClass(root, idOrClass);
		var found = null;
		try { found = root.FindChildTraverse(idOrClass); } catch (e) {}
		return isValid(found) ? found : null;
	}

	// 把一棵子树里所有文字收起来拼成一行。
	// 为什么不"找第一个有字的 Label"：游戏**没给聊天正文那个 Label 起 id**
	// （原版 snippet `ChatMessageContents_Text` 里就是裸的 `<Label text="{s:message_text}" />`），
	// 而一行里第一个有字的往往是发送者名字 —— 猜错的后果是"把玩家名当消息翻"。
	// 从 MessageContents 整棵子树收集，就不用猜了。
	//
	// ⚠ 例外：双语行内模式下，正文那一格里躺着**我们自己写进去的** "英文 | 中文"。
	// 直接收就会把中文当成下一条消息的原文（游戏回收行面板时尤其明显：新英文会被
	// 拼在旧中文后面）。所以先用 readRowText 把"我们写过的那一格"还原成原文。
	// 收到"装着我们那一格的容器"时**立刻停止往下走**：那一格是整份正文，子格子不必再数一遍，
	// 往上的祖先也不会各自再喊一遍。
	function collectText(panel) {
		var out = [];
		(function walk(p, depth) {
			if (!isValid(p) || depth > 6) return;
			var t = readRowText(p).replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
			if (t) out.push(t);
			if (inlineCellInside(p)) return;
			var kids = childrenOf(p);
			for (var i = 0; i < kids.length; i++) walk(kids[i], depth + 1);
		})(panel, 0);
		return out.join(" ").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
	}

	// 面板的 class 列表（游戏 CSS 是按 class 匹配的，看到 class 基本就知道排版规则）。
	// Panorama 没有"取全部 class"的接口，只能拿已知的几个逐个问。
	// **id 也要算进去**：有些关键节点（MessageContents / MessageSource / MessageText）
	// 游戏是靠 id 定位的，光看 class 会以为"这个容器什么都没有"。
	function panelClasses(p) {
		if (!isValid(p)) return "";
		var known = ["ChatMessage", "Expired", "MessageBody", "MessageSource", "MessageContents",
			"Text", "Ping", "ChatBubble", "TextContainer", "bubble_bg", "ChatLinesWrapper",
			"ChatLineContainer", "ChatLine", "ChatPersona", "SenderName", "ChannelName",
			"SenderLocalClient", "IsSelf", "DLChatTranslation", "DLChatOriginal",
			"DLChatBilingual", "DLChatTranslatedText", "DLChatChatInline",
			"DLChatPending", "DLChatFailed"];
		var hit = [];
		try { if (p.id) hit.push("#" + p.id); } catch (e) {}
		for (var i = 0; i < known.length; i++) {
			if (hasClass(p, known[i])) hit.push(known[i]);
		}
		return hit.join(".");
	}

	// 结构探针：把"译文挂到了哪儿、那一带长什么样"推给桥（`python scripts\mod_log.py` 能读）。
	// 只在真的插入译文时记一次（不是轮询），不会把串行通道灌满。
	// 用途：像"译文和原文叠在一起"这种现象，光看画面分不清是"容器是横向流"还是
	// "行高固定、不随内容长高" —— 这份 dump 一次就能分清，不用反复进游戏试。
	function logRowStructure(tag, host, rec) {
		try {
			var chain = [];
			var p = host;
			for (var i = 0; i < 3 && isValid(p); i++) {
				var id = "";
				try { id = p.id || ""; } catch (e) {}
				chain.push("{" + (id ? "#" + id : "") + panelClasses(p)
					+ " kids=" + childrenOf(p).length + "}");
				try { p = p.GetParent(); } catch (e) { break; }
			}
			// 尺寸和底色：这三个数是"看不见"类问题的判决书。
			//   lblH = 0  -> 标签压根没被量出高度（布局/宿主问题）
			//   lblH > 0 但画面没有 -> 颜色/底色问题
			//   hostH = 0 -> 宿主本身没尺寸，得换挂载点
			var box = function (x) {
				if (!isValid(x)) return -1;
				var w = -1, h = -1;
				try { w = (typeof x.GetWidth === "function") ? Math.round(x.GetWidth()) : -1; } catch (e) {}
				try { h = (typeof x.GetHeight === "function") ? Math.round(x.GetHeight()) : -1; } catch (e) {}
				return w + "x" + h;
			};
			var bg = "";
			try { bg = (rec && rec.trans && rec.trans.style) ? rec.trans.style.backgroundColor : ""; } catch (e) {}
			var vis = "?";
			try { vis = host.IsVisible(); } catch (e) {}
			log("struct:" + tag, {
				text: String((rec && rec.original) || "").substring(0, 24),
				host: chain.join(" < "),
				vis: vis,
				lbl: box(rec && rec.trans),
				hostBox: box(host),
				bg: bg
			});
		} catch (e) {}
	}

	function isLabel(p) {
		if (!isValid(p)) return false;
		try { if (p.type === "Label") return true; } catch (e) {}
		return false;
	}

	function readText(p) {
		if (!isValid(p)) return "";
		try { return String(p.text == null ? "" : p.text); } catch (e) { return ""; }
	}

	function writeText(p, value) {
		if (!isValid(p)) return false;
		try { p.text = String(value); return true; } catch (e) { return false; }
	}

	// ---- 双语行内模式：让"读过的话"还能读回原文 --------------------------------
	// 聊天窗双语是把中文拼进**游戏自己那格正文**里的（"英文 | 中文"），于是有个副作用：
	// collectText 会把这整串当成消息原文。两个后果，都很难看：
	//   ① 下一条消息的原文里混进上一条的中文（游戏回收行面板时最明显）；
	//   ② 重译时把中文一起送去翻译。
	// 所以写进去的那一刻把"这一格 = 哪个原文"记下来，读的时候再还原。
	// 只认带 DLChatChatInline 的行 —— 游戏换新消息、把这格整段改写时，我们记的那份
	// 就不算数了（回落到读到的文字），不会把旧原文套到新消息头上。
	var inlineRecs = [];

	function inlineFind(panel) {
		for (var i = 0; i < inlineRecs.length; i++) {
			if (inlineRecs[i].panel === panel) return inlineRecs[i];
		}
		return null;
	}

	function inlineRemember(panel, data) {
		var rec = inlineFind(panel);
		if (!rec) { rec = { panel: panel }; inlineRecs.push(rec); }
		rec.original = data.original;       // 那一格原本的文字
		rec.finalText = data.finalText;     // 我们写进去的 "英文 | 中文"（用来判断有没有被游戏改写）
		rec.cell = data.cell || null;       // 我们改写的**那一格**（身份比对；不能靠"有字的格子"列表，
		                                    // 因为悬停原文那个标签也在同一个容器里、也带原文，会被当成正文）
		rec.collected = data.collected;     // 这一格所属整行的正文（还原用）
		while (inlineRecs.length > 48) inlineRecs.shift();   // 聊天行会回收，别无限长
	}

	// 清掉一格的记录。**绝不能顺手把正文写回旧原文** —— 这时候那一格通常已经是
	// 游戏填进去的**新消息**了，写回去等于把新消息吃掉（离线测试台抓过这个 bug）。
	function inlineForget(panel) {
		for (var i = inlineRecs.length - 1; i >= 0; i--) {
			if (inlineRecs[i].panel === panel) inlineRecs.splice(i, 1);
		}
	}

	// 这一格是不是"我们写过的"：文字还跟当时写进去的一模一样才算（游戏改写后即作废）。
	function inlineEntryFor(panel) {
		if (!isValid(panel)) return null;
		var rec = inlineFind(panel);
		if (!rec || !rec.finalText) return null;
		if (readText(panel) !== rec.finalText) return null;
		return rec;
	}

	// 往上找一层"带 DLChatChatInline 的行"。行被游戏回收去显示别的话时，类会被摘掉，
	// 这条也就自然失效了。
	function inlineRowOf(panel) {
		var p = panel;
		for (var i = 0; i < 4 && isValid(p); i++) {
			if (hasClass(p, "DLChatChatInline") && inlineFind(p)) return p;
			try { p = p.GetParent(); } catch (e) { break; }
		}
		return null;
	}

	// 我们改写的那一格在不在这个容器里（用于"读到容器就用整行正文、并且不再往下走"）
	function inlineCellInside(panel) {
		var row = inlineRowOf(panel);
		if (!row) return null;
		var rec = inlineFind(row);
		if (!rec || typeof rec.collected !== "string" || !isValid(rec.cell)) return null;
		// 那一格必须还是"我们写的那份文字"：游戏把行回收去显示新消息时，格里的字被整段改写，
		// 这时候整行正文就作废了 —— 不然会把**上一条消息的原文/译文**当成这一行的内容报出去
		// （离线测试台抓到过：回收后探针仍然读到旧的那句 "go rosh"）。
		if (!inlineEntryFor(rec.cell)) return null;
		var p = rec.cell;
		for (var i = 0; i < 6 && isValid(p); i++) {
			if (p === panel) return rec;
			try { p = p.GetParent(); } catch (e) { break; }
		}
		return null;
	}

	// 读一格文字：
	//   · 我们改写的那一格 -> 还原成纯英文原文（中文不进"原文"）
	//   · 这一格的某个外层容器（而且容器里确实装着那一格）-> 直接用记下的整行正文
	//   · 其它 -> 原样读出
	//
	// ⚠ 两个坑都是离线测试台抓出来的：
	//   ① "是不是那一格"必须**身份比对**（记下来的格子引用），不能拿"容器里有字的格子"去猜 ——
	//      悬停原文那个标签也在同一个容器里、也带着原文，会被误当成正文；
	//   ② 只有"路径上真的经过那一格"的容器才能用整行正文。行的类挂在行容器上，从格子往上走
	//      每一层祖先都看得见它；不加 ② 的话，wrapper 和 #MessageContents 会各喊一遍正文，
	//      拼出来就是 "原文 原文 原文"。
	function readRowText(panel) {
		// 悬停原文那个标签（.DLChatOriginal）是我们自己造的副本，**永远不算正文**。
		// 不然行被游戏回收显示新消息时，它还留着上一条的原文，会被当成"这一行的文字"
		// 拼进去（离线测试台抓到过："need urn go rosh"）。
		if (hasClass(panel, "DLChatOriginal")) return "";
		// "翻译中"占位（.DLChatPending）和"翻译失败"提示（.DLChatFailed）同上，
		// 而且更要紧：它们是**加在原文后面**的，被读成正文的后果不是显示难看，
		// 而是下一轮扫描拿 "he is low ···" / "he is low 翻译失败" 当原文送去翻译
		// （离线测试台两个类各抓到过一次）。
		if (hasClass(panel, "DLChatPending") || hasClass(panel, "DLChatFailed")) return "";
		var own = inlineEntryFor(panel);
		if (own && own.cell === panel && typeof own.original === "string") return own.original;
		var rec = inlineCellInside(panel);
		if (rec) return rec.collected;
		return readText(panel);
	}

	function looksChinese(s) {
		return CJK_RE.test(s) && !KANA_RE.test(s) && !HANGUL_RE.test(s);
	}

	function looksEnglish(s) {
		return !CJK_RE.test(s) && !KANA_RE.test(s) && !HANGUL_RE.test(s) && ASCII_LETTER_RE.test(s);
	}

	// 非英语外语字面识别（日/韩/俄/希/泰/阿/重音拉丁），返回语言短码。
	// 日文假名与韩文谚文必须在纯汉字之前识别，否则含汉字日文会被当成中文跳过。
	function looksForeign(s) {
		if (KANA_RE.test(s)) return "ja";
		if (HANGUL_RE.test(s)) return "ko";
		if (CYRILLIC_RE.test(s)) return "ru";
		if (GREEK_RE.test(s)) return "el";
		if (THAI_RE.test(s)) return "th";
		if (ARABIC_RE.test(s)) return "ar";
		if (ACCENTED_LATIN_RE.test(s)) return "latin";
		return "";
	}

	// 是否包含任意语种的可翻译文本（过滤纯数字/纯标点/空串）
	function hasTranslatableChars(s) {
		return TRANSLATABLE_RE.test(String(s || ""));
	}

	// 字面上已明确属于目标语种时，在客户端 0ms 直接放行，避免无效请求。
	// 注意：en（拉丁字母可能是法/德/西/拼音）与 zh-TW（可能是简体中文）不做客户端误杀，
	// 交给桥与模型判别并由 normEq/already_target_language 去重。
	function alreadyTargetScript(s, tgt) {
		if (tgt === "zh") return looksChinese(s);
		if (tgt === "ja") return KANA_RE.test(s);
		if (tgt === "ko") return HANGUL_RE.test(s);
		if (tgt === "ru") return CYRILLIC_RE.test(s);
		if (tgt === "th") return THAI_RE.test(s);
		return false;
	}

	function normEq(a, b) {
		var na = String(a || "").toLowerCase().replace(NORM_EQ_RE, "");
		var nb = String(b || "").toLowerCase().replace(NORM_EQ_RE, "");
		return !!na && na === nb;
	}

	// 兼容旧内部命名
	function looksSlavic(s) { return looksForeign(s); }

	// ---------------------------------------------------------------- 通道探测
	// 两条通道，优先直连：
	//
	//   1) 直连 GET —— `$.AsyncWebRequest(url, {type:"GET", timeout})` 返回 Promise。
	//      这是引擎自带的 HTTP API（游戏内置的 chat_translator 就用它），每个请求
	//      彼此独立、没有导航竞争。**不能只用 typeof 判断**：函数在、但调用会同步抛
	//      "AsyncWebRequest has been removed"，所以必须真调一次看返回值。
	//   2) HTML 面板 —— 隐藏 <HTML> 面板 SetURL 打开桥的 /bridge 页面，页面 fetch 完
	//      把结果写进 document.title，这边轮询 panel.title。这条通道**首次导航之后
	//      可能不再触发 title 更新**（连续导航会失效），所以只当兜底，并且要盯着
	//      "页面存活标记" lct-alive 判断它到底有没有在干活。
	var channel = {
		mode: null,          // null=未探测  "http"=直连  "panel"=HTML 面板
		httpStyle: "",       // "promise"=新 API  "send"=旧 SendRequest API
		probeError: "",
		pageAlive: false,    // 面板通道：见过 lct-alive
		panelDead: false,    // 面板通道：导航过但一直没反应
		navCount: 0,         // 导航次数
		titleKind: "-",      // title 读回来的类型：s=字符串 o=其它 n=空
		srcAccepted: "-",    // SetURL 后能不能从 src 属性读回地址
		pingLocal: null,     // /ping 探针：localhost 能否加载并读回标题
		pingIp: null,        // /ping 探针：127.0.0.1 同上
		panelOnScreen: null, // 面板是否真的渲染中（聊天框开着才算）
		eventsRegistered: 0, // 成功注册了几个 HTML 面板事件
		eventErrors: 0,      // 注册失败数
		eventCount: 0,       // 收到过多少个面板事件（主通道是否活着）
		lastEventName: "",   // 最后一个事件名
		lastEventText: "",   // 最后一个事件带来的文本（前 400 字符）
		hotkey: "?",         // 快捷键绑定结果：恒为 "none"（F8 已废弃，见 noHotkey 注释）
		hints: {             // 桥随响应带回来的渲染提示（跟随设置即时生效）
			displayMode: "bilingual",
			outgoingMode: "bilingual",
			receiveTargetLang: "zh",
			sendTargetLang: "en",
			separator: " | ",
			bubbleTheme: "noir",
			bubbleFontSize: 14,
			showOriginal: true,
			receiveEnabled: true,
			sendEnabled: true,
			glossary: true,
			trigger: "double_space"
		}
	};

	// 头顶气泡 3 套 Deadlock 视觉预设（正常 / 翻译中 / 失败三态）与现代中文字体栈
	var BUBBLE_FONT_FAMILY = "\"Noto Sans SC\", \"HarmonyOS Sans SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", sans-serif";
	var BUBBLE_THEMES = {
		noir: {
			normal: {
				bg: "rgba(20, 18, 16, 0.91)", color: "#f3ebdc",
				border: "1px solid rgba(214, 180, 114, 0.28)", borderLeft: "3px solid #d6b472",
				radius: "2px 6px 6px 6px", shadow: "0px 1px 1px rgba(0, 0, 0, 0.75)"
			},
			pending: {
				bg: "rgba(20, 18, 16, 0.72)", color: "#bfb5a4",
				border: "1px solid rgba(214, 180, 114, 0.18)", borderLeft: "3px solid rgba(214, 180, 114, 0.45)",
				radius: "2px 6px 6px 6px", shadow: "0px 1px 1px rgba(0, 0, 0, 0.55)"
			},
			failed: {
				bg: "rgba(44, 21, 18, 0.92)", color: "#f5bfb2",
				border: "1px solid rgba(224, 108, 92, 0.35)", borderLeft: "3px solid #e06c5c",
				radius: "2px 6px 6px 6px", shadow: "0px 1px 1px rgba(0, 0, 0, 0.70)"
			}
		},
		soul: {
			normal: {
				bg: "rgba(16, 22, 20, 0.90)", color: "#eaf4f0",
				border: "1px solid rgba(90, 200, 168, 0.28)", borderLeft: "3px solid #5ac8a8",
				radius: "2px 6px 6px 6px", shadow: "0px 1px 1px rgba(0, 0, 0, 0.75)"
			},
			pending: {
				bg: "rgba(16, 22, 20, 0.70)", color: "#a4c2b8",
				border: "1px solid rgba(90, 200, 168, 0.18)", borderLeft: "3px solid rgba(90, 200, 168, 0.45)",
				radius: "2px 6px 6px 6px", shadow: "0px 1px 1px rgba(0, 0, 0, 0.55)"
			},
			failed: {
				bg: "rgba(44, 21, 18, 0.92)", color: "#f5bfb2",
				border: "1px solid rgba(224, 108, 92, 0.35)", borderLeft: "3px solid #e06c5c",
				radius: "2px 6px 6px 6px", shadow: "0px 1px 1px rgba(0, 0, 0, 0.70)"
			}
		},
		parchment: {
			normal: {
				bg: "rgba(229, 219, 200, 0.95)", color: "#1a1714",
				border: "1px solid rgba(90, 74, 48, 0.28)", borderLeft: "3px solid #a8823c",
				radius: "2px 5px 5px 5px", shadow: "none"
			},
			pending: {
				bg: "rgba(229, 219, 200, 0.72)", color: "#5e564a",
				border: "1px solid rgba(90, 74, 48, 0.18)", borderLeft: "3px solid rgba(168, 130, 60, 0.45)",
				radius: "2px 5px 5px 5px", shadow: "none"
			},
			failed: {
				bg: "rgba(246, 224, 218, 0.95)", color: "#7a241b",
				border: "1px solid rgba(186, 72, 58, 0.35)", borderLeft: "3px solid #c44a3b",
				radius: "2px 5px 5px 5px", shadow: "none"
			}
		}
	};
	var BUBBLE_CODE_TO_THEME = { n: "noir", s: "soul", p: "parchment" };
	var BUBBLE_THEME_TO_CODE = { noir: "n", soul: "s", parchment: "p" };

	function decodeBubbleCode(raw) {
		var s = String(raw || "").replace(/^\s+|\s+$/g, "").toLowerCase();
		if (!s) return null;
		var theme = BUBBLE_THEMES[s] ? s : (BUBBLE_CODE_TO_THEME[s.charAt(0)] || null);
		var size = null;
		if (s.length === 2 && "3456".indexOf(s.charAt(1)) !== -1) {
			size = 10 + Number(s.charAt(1));
		}
		return (theme || size) ? { theme: theme, size: size } : null;
	}

	function encodeBubbleCode(theme, size) {
		var code = BUBBLE_THEME_TO_CODE[theme] || "n";
		var n = Number(size) || 14;
		if (n < 13) n = 13;
		if (n > 16) n = 16;
		return code + String(n - 10);
	}

	function activeBubbleStyle() {
		var theme = channel.hints.bubbleTheme || "noir";
		if (!BUBBLE_THEMES[theme]) theme = "noir";
		var size = Number(channel.hints.bubbleFontSize || 14);
		if (size < 13 || size > 16) size = 14;
		return { theme: theme, size: size };
	}

	// 双语模式下中英之间拼什么（统一由桥通过 health / translate / settings 下发）。
	function separatorText() {
		var s = channel.hints.separator;
		return (typeof s === "string" && s) ? s : " | ";
	}

	// 译文显示方式（统一跟随网页设置页经桥下发的最新值）。
	function displayMode() {
		return channel.hints.displayMode || "bilingual";
	}

	var TARGET_LANG_LABEL = {
		zh: "简体中文", "zh-TW": "繁體中文", en: "英文", ja: "日语", ko: "韩语", ru: "俄语", th: "泰语"
	};
	var TARGET_LANG_SHORT = {
		zh: "简中", "zh-TW": "繁中", en: "英", ja: "日", ko: "韩", ru: "俄", th: "泰"
	};

	function receiveTargetLang() {
		var code = channel.hints.receiveTargetLang || "zh";
		return TARGET_LANG_LABEL[code] ? code : "zh";
	}

	function sendTargetLang() {
		var code = channel.hints.sendTargetLang || "en";
		return TARGET_LANG_LABEL[code] ? code : "en";
	}

	// 把桥响应里附带的渲染提示落进 channel.hints，并在气泡样式变更时立刻重绘可见气泡。
	// health 每 15s 心跳也会带这些字段：玩家在浏览器工作台点保存后无需重启或手刷即刻同步。
	function applyHints(result) {
		if (!result || typeof result !== "object") return false;
		var bubbleChanged = false;
		if (result.displayMode) channel.hints.displayMode = result.displayMode;
		if (result.outgoingMode) channel.hints.outgoingMode = result.outgoingMode;
		var rtl = result.rtl || result.receiveTargetLang;
		if (rtl && TARGET_LANG_LABEL[rtl]) {
			if (rtl !== channel.hints.receiveTargetLang) {
				channel.hints.receiveTargetLang = rtl;
				cacheClear();
			}
		}
		var stl = result.stl || result.sendTargetLang;
		if (stl && TARGET_LANG_LABEL[stl]) {
			channel.hints.sendTargetLang = stl;
		}
		if (typeof result.showOriginal === "boolean") {
			channel.hints.showOriginal = result.showOriginal;
		}
		if (typeof result.receiveEnabled === "boolean") {
			channel.hints.receiveEnabled = result.receiveEnabled;
		}
		if (typeof result.sendEnabled === "boolean") {
			channel.hints.sendEnabled = result.sendEnabled;
		}
		if (typeof result.gloss === "boolean") channel.hints.glossary = result.gloss;
		if (result.trigger) channel.hints.trigger = result.trigger;
		if (typeof result.separator === "string" && result.separator) {
			channel.hints.separator = result.separator;
		}
		if (typeof result.bt === "string" && result.bt) {
			var btHint = decodeBubbleCode(result.bt);
			if (btHint && btHint.theme && btHint.theme !== channel.hints.bubbleTheme) {
				channel.hints.bubbleTheme = btHint.theme;
				bubbleChanged = true;
			}
			if (btHint && btHint.size && btHint.size !== channel.hints.bubbleFontSize) {
				channel.hints.bubbleFontSize = btHint.size;
				bubbleChanged = true;
			}
		}
		if (bubbleChanged) restyleVisibleBubbles();
		return bubbleChanged;
	}

	// 运行时能力报告：探测结果都塞进这一行，方便一眼定位
	var apiProbe = {
		arity: -1,       // $.AsyncWebRequest.length（形参个数，能提示签名）
		retType: "-",    // 返回值类型：undef/null/object/function...
		keys: "-",       // 返回值自己的键（如果是对象）
		cbShape: "",     // 哪种调用形态的回调真的被触发了
		cbBody: ""       // 触发时拿到的内容（前 40 字符）
	};

	// 穷举调用形态：函数存在但返回既不是 Promise 也没有 SendRequest 时，
	// 很可能签名变了（比如 (url, callback) 或 options 里带 success）。这里每种形态
	// 都挂一个回调，谁真的被触发就说明签名是哪一种 —— 触发成功就等于拿到了可用通道。
	function probeApiShapes(url, done) {
		try { apiProbe.arity = $.AsyncWebRequest.length; } catch (e) {}
		var shapes = [
			{ key: "cb2", call: function (cb) { return $.AsyncWebRequest(url, cb); } },
			{ key: "optcb", call: function (cb) {
				return $.AsyncWebRequest(url, { type: "GET", timeout: 3000 }, cb); } },
			{ key: "inner", call: function (cb) {
				return $.AsyncWebRequest(url, { type: "GET", timeout: 3000,
					success: cb, onload: cb, callback: cb }); } },
			{ key: "obj", call: function (cb) {
				return $.AsyncWebRequest({ url: url, type: "GET", timeout: 3000 }, cb); } }
		];
		var idx = 0;
		function next() {
			if (idx >= shapes.length) { done(); return; }
			var shape = shapes[idx++];
			var settled = false;
			function finish(ok, body) {
				if (settled) return;
				settled = true;
				if (ok && !apiProbe.cbShape) {
					apiProbe.cbShape = shape.key;
					apiProbe.cbBody = String(body || "").substring(0, 40);
					done();
					return;
				}
				next();
			}
			var ret;
			try {
				ret = shape.call(function (a, b) {
					// 回调实参形态未知：谁看起来像 JSON 就用谁
					var cand = (typeof a === "string") ? a : (typeof b === "string" ? b : "");
					var good = false;
					try { JSON.parse(cand); good = true; } catch (e) { good = false; }
					finish(good, cand);
				});
			} catch (e) {
				next();
				return;
			}
			if (apiProbe.retType === "-") {
				apiProbe.retType = (ret === undefined) ? "undef"
					: (ret === null ? "null" : typeof ret);
				if (ret && typeof ret === "object") {
					var ks = [];
					try {
						for (var k in ret) { ks.push(k); if (ks.length >= 4) break; }
					} catch (e) {}
					apiProbe.keys = ks.length ? ks.join(",") : "(none)";
				}
			}
			try { $.Schedule(2.0, function () { finish(false, ""); }); }
			catch (e) { finish(false, ""); }
		}
		next();
	}

	// 一行诊断码，直接显示在状态行里。格式：
	//   P:<探测> A:<形参个数> R:<返回类型> K:<返回对象键> C:<可用回调形态>
	//   S:<SetURL> T:<title 类型> A:<存活标记> N:<导航次数> R:<src 回读> G:<ping>
	// HTML 面板事件的读回通道
	// ---------------------------------------------------------------------------
	// 这是**主通道**：隐藏面板导航后，引擎会抛出 HTML 面板相关事件，标题就在事件参数里。
	// 只轮询 panel.title 是不够的 —— 实测这个版本里 panel.title 一直是空的（诊断码 T:n），
	// 于是页面明明加载成功了我们也读不到，表现成"面板未加载"。事件名是引擎接口事实，
	// 逐个注册、谁先带来我们要的字符串就用谁。
	var PANEL_EVENTS = [
		"HTMLContentLoaded", "HTMLLoadPage", "HTMLStartRequest", "HTMLFinishRequest",
		"HTMLURLChanged", "HTMLChangedTitle", "HTMLTitle"
	];

	// 事件参数形态未知：字符串直接用，对象则挨个试常见字段，再退到属性读取
	function eventText(arg) {
		if (arg == null) return "";
		try { if (typeof arg === "string") return arg; } catch (e) {}
		var keys = ["title", "url", "src", "text"];
		for (var i = 0; i < keys.length; i++) {
			try {
				var v = arg[keys[i]];
				if (typeof v === "string" && v) return v;
			} catch (e) {}
		}
		try {
			if (typeof arg.GetAttributeString === "function") {
				return String(arg.GetAttributeString("title", "")
					|| arg.GetAttributeString("url", "")
					|| arg.GetAttributeString("src", "") || "");
			}
		} catch (e) {}
		return "";
	}

	function registerPanelEvents() {
		channel.eventsRegistered = 0;
		for (var i = 0; i < PANEL_EVENTS.length; i++) {
			(function (name) {
				try {
					$.RegisterForUnhandledEvent(name, function () {
						var parts = [];
						for (var a = 0; a < arguments.length; a++) {
							var t = eventText(arguments[a]);
							if (t) parts.push(t);
						}
						if (!parts.length) return;
						channel.eventCount += 1;
						channel.lastEventName = name;
						channel.lastEventText = parts.join(" ").substring(0, 400);
						bus.onPanelText(channel.lastEventText);
					});
					channel.eventsRegistered += 1;
				} catch (e) {
					channel.eventErrors += 1;
				}
			})(PANEL_EVENTS[i]);
		}
	}

	// ---------------------------------------------------------------- 状态辅助与免鼠标快捷开关
	// 游戏内零弹窗：全部配置统一在浏览器工作台 http://localhost:8791/settings 完成，
	// 保存后经心跳自动热同步；对局内仅留 8px 状态灯、自动淡出状态行与 /ty on|off 命令。
	function findPanelById(id) {
		var root = null;
		try { root = $.GetContextPanel(); } catch (e) { return null; }
		var found = null;
		try { found = root.FindChildTraverse(id); } catch (e) {}
		return isValid(found) ? found : null;
	}

	// 聊天命令 /ty on | /ty off：不用唤鼠标，一键静音或恢复收发翻译，并异步写回桥端。
	function setAllEnabled(on) {
		var want = !!on;
		channel.hints.receiveEnabled = want;
		channel.hints.sendEnabled = want;
		status.show(want ? "通译已恢复翻译" : "通译已暂停（输入 /ty on 恢复）", 4);
		bus.send("settings", { receive_enabled: want, send_enabled: want },
			REQUEST_TIMEOUT, function (res) {
				if (res && !res.ok) {
					status.show("同步开关失败：" + shortError(res.error), 5);
				}
			});
	}

	// 快捷键：**不提供了**。曾经用 $.RegisterKeyBind 试绑 F8，实测按了没反应。
	// channel.hotkey 这个字段保留：串口工具（scripts/mod_log.py）会读它，恒为 "none"。
	function noHotkey() {
		channel.hotkey = "none";
	}

	// 自检钩子：给离线测试台（scripts/js_check.js）用，直接驱动热同步与连接状态路径。
	function exportSelfTest() {
		globalThis.DLChatSelfTest = function () {
			var report = [];
			function step(name, fn) {
				try { fn(); report.push(name + ":ok"); }
				catch (e) { report.push(name + ":FAIL(" + e + ")"); }
			}
			step("hintsSync", function () {
				var oldBt = encodeBubbleCode(channel.hints.bubbleTheme, channel.hints.bubbleFontSize);
				var oldSep = channel.hints.separator;
				var oldTrig = channel.hints.trigger;
				var oldRecv = channel.hints.receiveEnabled;
				var oldSend = channel.hints.sendEnabled;
				var oldRecvLang = channel.hints.receiveTargetLang || "zh";
				var oldSendLang = channel.hints.sendTargetLang || "en";
				applyHints({
					bt: "s5", separator: " · ", trigger: "triple_space",
					receiveEnabled: false, sendEnabled: false, rtl: "en", stl: "ja"
				});
				if (channel.hints.bubbleTheme !== "soul" || channel.hints.bubbleFontSize !== 15) {
					throw new Error("bt hints 没同步");
				}
				if (separatorText() !== " · ") throw new Error("separator hints 没同步");
				if (channel.hints.receiveEnabled !== false || channel.hints.sendEnabled !== false) {
					throw new Error("receive/send hints 没同步");
				}
				if (receiveTargetLang() !== "en") throw new Error("receiveTargetLang hints 没同步");
				if (sendTargetLang() !== "ja") throw new Error("sendTargetLang hints 没同步");
				applyHints({
					bt: oldBt, separator: oldSep, trigger: oldTrig,
					receiveEnabled: oldRecv, sendEnabled: oldSend,
					receiveTargetLang: oldRecvLang, sendTargetLang: oldSendLang
				});
			});
			step("universalLang", function () {
				if (!hasTranslatableChars("au secours mid") || !hasTranslatableChars("中路没人")
					|| !hasTranslatableChars("مرحبا") || hasTranslatableChars("12345!!!")) {
					throw new Error("hasTranslatableChars 判定异常");
				}
				if (!alreadyTargetScript("中路没人", "zh") || alreadyTargetScript("中路助けて", "zh")) {
					throw new Error("alreadyTargetScript(zh) 判定异常");
				}
				if (alreadyTargetScript("中路没人", "zh-TW") || alreadyTargetScript("au secours mid", "en")) {
					throw new Error("zh-TW/en 不应客户端误杀");
				}
				if (!alreadyTargetScript("мид пусто", "ru") || !normEq("Mid No!", "mid no")) {
					throw new Error("ru/normEq 判定异常");
				}
			});
			step("toggleAll", function () {
				setAllEnabled(false);
				if (channel.hints.receiveEnabled !== false || channel.hints.sendEnabled !== false) {
					throw new Error("setAllEnabled(false) 未生效");
				}
				setAllEnabled(true);
				if (channel.hints.receiveEnabled !== true || channel.hints.sendEnabled !== true) {
					throw new Error("setAllEnabled(true) 未生效");
				}
			});
			return report.join(" | ");
		};

		globalThis.DLChatSelfTestHints = function () {
			return JSON.stringify(channel.hints);
		};

		// 传输层探针：给离线测试台看"请求到底发出去了没有"
		globalThis.DLChatSelfTestBus = function () {
			try {
				return "mode=" + channel.mode + " probe=" + channel.probeError
					+ " up=" + bus.bridgeUp + " inflight=" + (bus.inflight ? bus.inflight.op : "-")
					+ " queued=" + bus.queue.length
					+ " panel=" + !!bus.findPanel();
			} catch (e) { return "bus_probe_threw:" + e; }
		};
		globalThis.DLChatSelfTestConnection = function () {
			var oldUp = bus.bridgeUp, oldFailures = bus.consecutiveFailures;
			var oldKeySet = bus.keySet, oldBackendErr = bus.backendError;
			var label = status.el(), oldText = readText(label), oldHideAt = status.hideAt;
			var dot = findPanelById("DLChatDot"), out = [];
			function check(name, up, failures, keySet, backendErr, res, phrase, cls) {
				bus.bridgeUp = up;
				bus.consecutiveFailures = failures;
				bus.keySet = keySet;
				bus.backendError = backendErr;
				updateDot();
				showHealthResult(res);
				var actual = readText(label);
				out.push(name + ":" + (actual.indexOf(phrase) !== -1
					&& hasClass(dot, cls) ? "ok" : "FAIL(" + actual + ")"));
			}
			try {
				check("transient", true, 1, true, "", { ok: false, error: "timeout" },
					"可用", "DLChatDotWarn");
				check("checking", false, 1, null, "", { ok: false, error: "timeout" },
					"确认连接", "DLChatDotWarn");
				check("unavailable", false, 2, null, "", { ok: false, error: "timeout" },
					"当前界面暂未连通", "DLChatDotBad");
				check("noKey", true, 0, false, "", { ok: true, keySet: false },
					"8791/settings", "DLChatDotWarn");
				check("apiError", true, 0, true, "账户余额不足", { ok: true, keySet: true },
					"余额不足", "DLChatDotWarn");
				check("recovered", true, 0, true, "", { ok: true, keySet: true },
					"就绪", "DLChatDotOk");
			} finally {
				bus.bridgeUp = oldUp;
				bus.consecutiveFailures = oldFailures;
				bus.keySet = oldKeySet;
				bus.backendError = oldBackendErr;
				updateDot();
				if (label) writeText(label, oldText);
				status.hideAt = oldHideAt;
			}
			return out.join(" | ");
		};
		globalThis.DLChatSelfTestProbe = function (row) {
			try {
				var info = readMessageRow(row, "chat");
				if (!info) return "info=null";
				return "text=" + JSON.stringify(info.text)
					+ " surface=" + info.surface
					+ " own=" + info.own + " quick=" + info.quick
					+ " sender=" + JSON.stringify(info.sender)
					+ " skip=" + JSON.stringify(shouldSkipRow(info))
					+ " hasContents=" + isValid(info.contents);
			} catch (e) {
				return "probe_threw:" + e;
			}
		};

		// 识别层摘要：给离线测试台用。它**主动调用真实扫描函数**（不是复制一套逻辑），
		// 所以"读一行"的规则改了、测试台立刻跟着变。
		// 挂载点验证：把译文**真的画一遍**，然后报告它挂到了哪个容器下面。
		// 不需要桥：先往本地缓存塞一条译文，再走正常的"命中缓存"路径。
		// 这条是给"译文贴错容器"（气泡跑到外面、聊天窗叠字）兜底的断言。
		globalThis.DLChatSelfTestAttach = function (row, text, chinese) {
			try {
				var info = readMessageRow(row, "chat");
				if (!info) return "info=null";
				var rec = {
					panel: row, contents: info.contents, textLabel: info.textLabel || null,
					original: info.text, own: false, quick: false, surface: info.surface,
					chinese: "", orig: null, trans: null, logged: true,
					applied: false, pending: false, retry: 0
				};
				cachePut(text, chinese);
				translateRowText(rec, text);
				var parent = null;
				var parentClasses = "";
				try {
					parent = rec.trans ? rec.trans.GetParent() : null;
					parentClasses = panelClasses(parent);
				} catch (e) {}
				var hostClasses = panelClasses(rec.contents);
				// 底色和尺寸：这两个是"看不见"类问题的判据。
				// 官方聊天样式会把字画在白色气泡上，所以译文必须自带底色；
				// 官方容器又有固定尺寸和 overflow，所以译文必须有贴合内容的宽高。
				var bg = "";
				try { bg = (rec.trans && rec.trans.style) ? rec.trans.style.backgroundColor : ""; } catch (e) {}
				var box = function (x) {
					if (!isValid(x)) return "-";
					var w = -1, h = -1;
					try { w = (typeof x.GetWidth === "function") ? Math.round(x.GetWidth()) : -1; } catch (e) {}
					try { h = (typeof x.GetHeight === "function") ? Math.round(x.GetHeight()) : -1; } catch (e) {}
					return w + "x" + h;
				};
				return "surface=" + info.surface
					+ " host=" + (hostClasses || "(none)")
					+ " textParent=" + (parentClasses || "(none)")
					+ " attached=" + isValid(rec.trans)
					+ " sameHost=" + (parent === rec.contents)
					+ " bg=" + JSON.stringify(bg)
					+ " lbl=" + box(rec.trans)
					+ " hostBox=" + box(rec.contents);
			} catch (e) {
				return "attach_threw:" + e;
			}
		};

		// 聊天窗"双语行内"自检：**不改全局模式**（host 里的 hints 是桥下发的，测试台不该动），
		// 直接验那两件最容易做错的事 ——
		//   ① 正文那一格写成了 "英文 + 分隔符 + 中文"（而不是另起一个标签挂在气泡下面被裁掉）；
		//   ② 行上带 DLChatChatInline，用来把"悬停显示原文"那份收掉。
		// 返回的字符串是给离线测试台断言用的，格式别随便改。
		globalThis.DLChatSelfTestInline = function (row, text, chinese) {
			try {
				var info = readMessageRow(row, "chat");
				if (!info) return "info=null";
				var rec = {
					panel: row, contents: info.contents, textLabel: info.textLabel || null,
					original: info.text, own: false, quick: false, surface: "chat",
					chinese: "", orig: null, trans: null, logged: true,
					applied: false, pending: false, retry: 0
				};
				var settled = false;
				cachePut(text, chinese);
				translateRowText(rec, text);
				if (!rec.pending && rec.applied) settled = true;
				var host = translationHost(rec);
				var target = rec.textLabel;
				if (!isValid(target)) target = findTextLabel(host);
				var shown = readText(target);
				var origLbl = isValid(rec.orig) ? readText(rec.orig) : "(none)";
				var want = rec.original + (separatorText() || " | ") + chinese;
				return "surface=" + info.surface
					+ " settled=" + settled
					+ " text=" + JSON.stringify(shown)
					+ " want=" + JSON.stringify(want)
					+ " match=" + (shown.indexOf(chinese) !== -1
						&& shown.indexOf(rec.original) === 0)
					+ " inline=" + hasClass(row, "DLChatChatInline")
					+ " bilingualClass=" + hasClass(row, "DLChatBilingual")
					+ " orig=" + JSON.stringify(origLbl);
			} catch (e) {
				return "inline_threw:" + e;
			}
		};

		globalThis.DLChatSelfTestRows = function () {
			var before = rows.length;
			surfaceCache.chatAt = -10;
			surfaceCache.bubbleAt = -10;
			surfaceCache.lobbyAt = -10;
			try { scanAllSurfaces(); } catch (e) { return "scan:FAIL(" + e + ")"; }
			var counts = {};
			var queued = [];
			for (var i = 0; i < rows.length; i++) {
				var r = rows[i];
				var key = r.skipped || ((r.pending || r.applied) ? "translated" : "unknown");
				counts[key] = (counts[key] || 0) + 1;
				// "本轮新排进翻译的"：算完就清标记，避免跨轮重复计数
				if (r.queuedNow) { queued.push(r.original); r.queuedNow = false; }
			}
			var parts = [];
			for (var k in counts) parts.push(k + "=" + counts[k]);
			var detail = [];
			for (var m = 0; m < rows.length; m++) {
				var one = rows[m];
				if (!one.skipped) {
					detail.push(JSON.stringify({
						t: one.original, s: one.surface, p: !!one.pending,
						a: !!one.applied, r: one.retry || 0
					}));
				}
			}
			return "rows=" + rows.length + "(+" + (rows.length - before) + ") "
				+ parts.sort().join(",") + " | queued=" + JSON.stringify(queued)
				+ (detail.length ? " | detail=" + detail.join(" ") : "");
		};

		// 给测试台的探针：**用真正扫描时那个入口**（readMessageRow）读一行，而不是
		// 自己按 class 猜。scanAllSurfaces 判定"这一行是什么文字"用的就是它，
		// 所以占位有没有污染正文，只有它能给出实话。
		// （老钩子 DLChatSelfTestProbe 把 surface 硬写成 "chat"，对气泡行会读错地方。）
		function probeRowInfo(row) {
			try {
				var info = readMessageRow(row, null);
				if (!info) return "info=null";
				return "surface=" + info.surface + " text=" + JSON.stringify(info.text)
					+ " skip=" + JSON.stringify(shouldSkipRow(info));
			} catch (e) { return "probe_threw:" + e; }
		}

		// "翻译中"占位的自检：别人发来的消息要等 1 秒多才有译文，中间这一段
		// 屏幕上原本什么都不发生。这里把**真实的那条路**跑一遍（不是复制一套逻辑）：
		//   ① 延迟没到 -> 不许显示（缓存命中 0ms，无脑显示会闪）
		//   ② 延迟到了 -> 占位要出现，而且**不能被当成消息原文**读回去
		//   ③ 译文到了   -> 原地换成译文，占位收干净
		//   ④ 行被回收   -> 旧占位收掉，按新消息重来
		// 时间靠把 pendingSince 往前拨来推进（测试台的 $.Schedule 桩不带时间）。
		// keepRow=true 时不模拟"行被回收"，留给测试台接着验别的（比如再扫一轮）。
		globalThis.DLChatSelfTestPending = function (row, text, chinese, keepRow) {
			try {
				var info = readMessageRow(row, "chat");
				if (!info) return "info=null";
				cacheForget(text);                       // 别让别的用例灌进来的缓存干扰
				var rec = rowRecord(row);
				if (!rec) {
					rec = {
						panel: row, contents: info.contents, textLabel: info.textLabel || null,
						original: info.text, own: false, quick: false, surface: info.surface,
						chinese: "", orig: null, trans: null, logged: true,
						applied: false, pending: false, retry: 0,
						pendingLabel: null, pendingShown: false, pendingShownText: null,
						pendingSince: 0, settleBy: 0, queuedAt: 0, inlinePending: false,
						failed: false, fails: 0, failedMarked: false, failedAt: 0
					};
					rows.push(rec);
				}
				var out = [];
				translateRowText(rec, text);              // 真实入口：进 pending、发请求
				pendingTick(nowSeconds());                // 延迟没到
				out.push("early=" + (rec.pendingShown ? "shown" : "none"));
				rec.pendingSince = 0;                     // 把时钟往前拨到"早就该显示了"
				pendingTick(nowSeconds());
				out.push("delayed=" + (rec.pendingShown ? "shown" : "none"));
				out.push("label=" + JSON.stringify(readText(rec.pendingLabel)));
				out.push("cls=" + hasClass(rec.pendingLabel, "DLChatPending"));
				// 内联底色：气泡那一路全靠它（官方 HUD 的长选择器不覆盖我们注入的标签）。
				// 顺手验"占位和真译文的底色确实不一样" —— 一样的话玩家分不出翻没翻好。
				var pendBg = "";
				try { pendBg = (rec.pendingLabel && rec.pendingLabel.style) ? rec.pendingLabel.style.backgroundColor : ""; } catch (e) {}
				out.push("bg=" + JSON.stringify(pendBg));
				// 这一格（聊天窗就是游戏自己的正文格）现在长什么样：测试台拿它确认
				// "英文 | ···"。要在这里报，**不能**等回收那一步之后再读（那时已被改成新消息）。
				out.push("cell=" + JSON.stringify(readText(rec.textLabel)));
				// 占位绝不能进"消息原文"：否则下一轮会拿 "he is low ···" 去翻译。
				// clean 查的是 collectText，probe 查的是**真正扫描用的** readMessageRow
				// （两个都得干净：collectText 是它的一部分，但只有 probe 能看出
				// "占位挂在行容器下、被祖先那一层拼进去"这种漏网）。
				out.push("clean=" + (collectText(rec.panel) === text));
				out.push("probe={" + probeRowInfo(rec.panel) + "}");
				applyTranslation(rec, chinese);           // 译文到达
				out.push("after=" + JSON.stringify(readText(rec.trans)));
				out.push("afterCls=" + hasClass(rec.trans, "DLChatPending"));
				// 真译文必须把 .DLChatTranslation 加回来（两个类是互斥的，见 setPendingVisual）
				out.push("afterTransCls=" + hasClass(rec.trans, "DLChatTranslation"));
				var afterBg = "";
				try { afterBg = (rec.trans && rec.trans.style) ? rec.trans.style.backgroundColor : ""; } catch (e) {}
				out.push("afterBg=" + JSON.stringify(afterBg));
				out.push("afterClean=" + (collectText(rec.panel) === text));
				out.push("afterProbe={" + probeRowInfo(rec.panel) + "}");
				out.push("samePanel=" + (rec.pendingLabel === rec.trans));
				if (keepRow === "keep") return out.join(" ");
				// 行被游戏回收去显示别的消息：旧占位必须收掉，否则会挂在新消息下面
				var cell = rec.textLabel;
				if (isValid(cell)) writeText(cell, "push now");
				pendingTick(nowSeconds());
				out.push("recycledGone=" + !rec.pendingShown);
				out.push("recycledRead=" + JSON.stringify(readRowText(cell)));
				return out.join(" ");
			} catch (e) {
				return "pending_threw:" + e;
			}
		};

		// 翻不出来的自检：原来这种情况是**完全没有反馈**（英文留在那儿，什么都不说）。
		// 现在至少在这一行上标一下，而且失败提示不能被读成消息原文。
		globalThis.DLChatSelfTestPendingFail = function (row, text) {
			try {
				var info = readMessageRow(row, "chat");
				if (!info) return "info=null";
				cacheForget(text);
				var rec = rowRecord(row);
				if (!rec) {
					rec = {
						panel: row, contents: info.contents, textLabel: info.textLabel || null,
						original: info.text, own: false, quick: false, surface: info.surface,
						chinese: "", orig: null, trans: null, logged: true,
						applied: false, pending: false, retry: 0,
						pendingLabel: null, pendingShown: false, pendingShownText: null,
						pendingSince: 0, settleBy: 0, queuedAt: 0, inlinePending: false,
						failed: false, fails: 0, failedMarked: false, failedAt: 0
					};
					rows.push(rec);
				}
				translateRowText(rec, text);
				rec.pendingSince = 0;
				pendingTick(nowSeconds());
				markRowFailed(rec, "timeout");            // 等价于"请求卡死 / 重试预算用完"
				pendingTick(nowSeconds());
				var out = [];
				out.push("failed=" + rec.failedMarked);
				out.push("text=" + JSON.stringify(readText(rec.pendingLabel)));
				out.push("cls=" + hasClass(rec.pendingLabel, "DLChatFailed"));
				out.push("clean=" + (collectText(rec.panel) === text));
				rec.failedAt = nowSeconds() - FAIL_SHOW_SECONDS - 1;   // 提示停留时间到
				pendingTick(nowSeconds());
				out.push("cleared=" + !rec.failedMarked);
				// 提示收掉之后这一格还剩什么：聊天窗不能留一个孤零零的分隔符（"英文 |"）
				out.push("cellAfter=" + JSON.stringify(readText(rec.textLabel)));
				return out.join(" ");
			} catch (e) {
				return "pending_fail_threw:" + e;
			}
		};

		// 错误文案：玩家看到的那句话，必须永远是可读的原因。
		// 血泪教训：曾经把整个响应对象传给 shortError()，String({}) -> "[object Object]"，
		// 游戏里显示"翻译失败（[object Object]）"——等于没给任何排查线索。
		// 这里把"传对象 / 传空 / 传机器码 / 传中文说明"四种形态都钉住。
		globalThis.DLChatSelfTestErrors = function () {
			var out = [];
			function step(name, fn) {
				try { out.push(name + "=" + fn()); }
				catch (e) { out.push(name + ":FAIL(" + e + ")"); }
			}
			// 1) 完整响应对象（就是出 bug 的那次调用形态）
			step("objectRes", function () {
				return shortError({ ok: false, error: "API Key 无效或未设置" });
			});
			// 2) 对象里没有可读原因
			step("objectNoReason", function () {
				return shortError({ ok: false });
			});
			// 3) 空的 / 未定义的响应（桥没回包）
			step("emptyObj", function () { return shortError({}); });
			step("undef", function () { return shortError(undefined); });
			step("nullRes", function () { return shortError(null); });
			// 4) 机器码要翻译成人话
			step("codeTimeout", function () { return shortError("timeout_no_response"); });
			step("codeTooLong", function () { return shortError("payload_too_long"); });
			// 5) 桥返回的中文说明要原样给出（不能砍掉"去哪配 Key"）
			step("chineseHint", function () {
				return shortError("API Key 无效或未设置（在 http://localhost:8791/settings 里填）");
			});
			// 6) 断言：任何形态都不许出现 [object Object]
			var shapes = [{ ok: false, error: "x" }, {}, undefined, null, 0, "internal_error: boom"];
			for (var i = 0; i < shapes.length; i++) {
				var got = String(shortError(shapes[i]));
				if (got.indexOf("[object") !== -1) out.push("BAD_objectString=" + got);
			}
			return out.join(" ");
		};
		globalThis.DLChatSelfTestSettlement = function () {
			var text = "selftest-settle-once";
			var previousFailure = lastFailure;
			var previousAlive = channel.pageAlive;
			var result = [];
			try {
				lastFailure = { text: "", at: 0 };
				var rec = { pending: true, panel: null, contents: null, fails: 0 };
				settleRowText(text, "已译", [rec], { ok: true });
				result.push("success:" + (!rec.pending && !lastFailure.text ? "ok" : "FAIL"));
				settleRowText(text, "", [rec], null); // 已收尾的行不能再报“桥没响应”
				result.push("duplicate:" + (!lastFailure.text ? "ok" : "FAIL"));

				var job = { op: "translate" }, calls = 0;
				var fake = { inflight: job, panel: null, applyResult: function () { calls += 1; } };
				channel.pageAlive = true;
				bus.timeoutPanel.call(fake, job);
				bus.timeoutPanel.call(fake, job);
				result.push("timeoutOnce:" + (calls === 1 && !fake.inflight ? "ok" : "FAIL"));
			} catch (e) {
				result.push("threw:FAIL(" + e + ")");
			} finally {
				cacheForget(text);
				lastFailure = previousFailure;
				channel.pageAlive = previousAlive;
			}
			return result.join(" | ");
		};

		// 本轮新增的三块逻辑也拉进离线测试台：都是"纯计算"，不需要桥在线。
		//   · 输入正文的清洗（换行/连续空格）
		//   · 译文缓存（同一句只翻一次）
		//   · 队列优先级（玩家输入插队）
		globalThis.DLChatSelfTestQueue = function () {
			var out = [];
			function step(name, fn) {
				try { var v = fn(); out.push(name + ":" + (v === undefined ? "ok" : v)); }
				catch (e) { out.push(name + ":FAIL(" + e + ")"); }
			}

			step("sanitize", function () {
				if (sanitizeBody("小心\n对面  绕后 ") !== "小心 对面 绕后") {
					throw new Error("清洗结果: " + JSON.stringify(sanitizeBody("小心\n对面  绕后 ")));
				}
				if (sanitizeBody("中文\r\n\r\n英文") !== "中文 英文") {
					throw new Error("换行没压平");
				}
				if (sanitizeBody(null) !== "") throw new Error("null 没处理");
				return "ok";
			});

			step("cache", function () {
				// 这是测试台自己的缓存实例：不往真实缓存里灌测试数据
				var map = {}, order = [];
				function get(t) {
					var hit = map[t];
					if (typeof hit !== "string") return null;
					var at = order.indexOf(t);
					if (at !== -1) { order.splice(at, 1); order.push(t); }
					return hit;
				}
				function put(t, v) {
					if (typeof map[t] !== "string") order.push(t);
					map[t] = v;
					while (order.length > 3) delete map[order.shift()];
				}
				put("b b b", "撤撤撤");
				if (get("b b b") !== "撤撤撤") throw new Error("命中不了");
				// 超过上限要被淘汰（防内存无限长）
				put("a", "1"); put("b", "2"); put("c", "3");
				if (get("b b b") !== null) throw new Error("超上限没淘汰");
				// 换行/空格不同的同一句必须算不同 key（不能张冠李戴）
				if (get("b b  b") !== null) throw new Error("key 被错误归一化");
				return "ok";
			});

			step("priority", function () {
				// 队列是严格串行的，玩家自己触发的（lane=fast）必须排到前面去，
				// 否则要排在屏幕上那堆聊天行后面 —— 那是体感上最像"卡住"的地方。
				var q = [], seq = 0;
				function push(lane) {
					var job = { n: ++seq, lane: lane || "bg" };
					if (lane === "fast") {
						var at = 0;
						while (at < q.length && q[at].lane === "fast") at++;
						q.splice(at, 0, job);
					} else {
						q.push(job);
					}
					return job;
				}
				push(); push(); push();                 // 三条后台（聊天行）
				var mine = push("fast");                // 玩家输入
				if (q[0] !== mine) throw new Error("插队没生效，队首是 " + q[0].n);
				var mine2 = push("fast");               // 再来一条玩家输入
				if (q[1] !== mine2) throw new Error("第二条插队位置不对");
				if (q[2].lane !== "bg") throw new Error("后台任务被挤没了");
				return "ok";
			});

			return out.join(" | ");
		};
	}

	// 状态灯：
	//   绿 = 桥在线且已配好 Key（或本地模式）、无翻译业务报错
	//   黄 = 桥在线但缺 API Key / 云端翻译报错（401/402/网络等） / 有一次通信波动
	//   红 = 当前界面连续连不上本机翻译桥
	function updateDot() {
		var dot = findPanelById("DLChatDot");
		if (!dot) return;
		var up = bus.bridgeUp;
		var degraded = (up && (bus.consecutiveFailures > 0 || bus.keySet === false || !!bus.backendError))
			|| (!up && bus.consecutiveFailures > 0 && bus.consecutiveFailures < 2);
		setClass(dot, "DLChatDotOk", up && !degraded);
		setClass(dot, "DLChatDotWarn", degraded);
		setClass(dot, "DLChatDotBad", !up && bus.consecutiveFailures >= 2);
	}

	function diag() {
		if (channel.mode === "image") return "P:image M:" + imageChannel.mode + " V:" + (imageChannel.ready ? 1 : 0)
			+ " U:" + Math.round(imageChannel.unitX * 10) / 10 + "x" + Math.round(imageChannel.unitY * 10) / 10
			+ (imageChannel.lastProbe ? (" S:" + imageChannel.lastProbe) : "")
			+ " H:" + imageChannel.baseIndex + " Pt:" + (BRIDGE_PORTS[imageChannel.portIndex] || BRIDGE_PORT)
			+ " N:" + imageChannel.nonce + " F:" + bus.consecutiveFailures
			+ (imageChannel.lastError ? (" E:" + imageChannel.lastError) : "");
		var p = channel.mode === "http"
			? ("ok-" + (channel.httpStyle || "?"))
			: (channel.probeError || "?").replace(/^threw:/, "threw");
		return "P:" + p.substring(0, 12)
			+ " A:" + apiProbe.arity
			+ " R:" + apiProbe.retType
			+ " K:" + apiProbe.keys.substring(0, 16)
			+ " C:" + (apiProbe.cbShape || "-")
			+ " V:" + (channel.panelOnScreen === null ? "-" : (channel.panelOnScreen ? 1 : 0))
			+ " E:" + channel.eventCount + "/" + channel.eventsRegistered
			+ " T:" + channel.titleKind
			+ " N:" + channel.navCount
			+ " G:" + (channel.pingLocal === null ? "-" : (channel.pingLocal ? 1 : 0))
			+ "/" + (channel.pingIp === null ? "-" : (channel.pingIp ? 1 : 0));
	}

	// 面板是不是真的"在屏幕上"：一路往上看父节点，任何一层 visible=false 就说明
	// 整棵子树都没渲染。**这点很关键**：聊天面板关着的时候 CitadelChat 是收起的，
	// 里面的 HTML 面板不会渲染 —— 此时 SetURL 导航会被丢掉，而且有可能把面板弄成
	// "死面板"，之后怎么导航都没反应（"面板未加载"就是这么来的）。
	function panelOnScreen(panel) {
		if (!isValid(panel)) return false;
		var node = panel;
		for (var depth = 0; depth < 8 && isValid(node); depth++) {
			try { if (node.visible === false) return false; } catch (e) {}
			try {
				if (typeof node.IsVisible === "function" && !node.IsVisible()) return false;
			} catch (e) {}
			try { node = node.GetParent(); } catch (e) { break; }
		}
		return true;
	}

	// 等面板真的显示出来再发请求；期间只轮询、不导航
	function waitForPanel(deadline, done) {
		var panel = bus.findPanel();
		if (!panel) { done(false); return; }
		if (panelOnScreen(panel)) { done(true); return; }
		if (nowSeconds() > deadline) { done(false); return; }
		try { $.Schedule(0.5, function () { waitForPanel(deadline, done); }); }
		catch (e) { done(false); }
	}

	// 导航探针：让隐藏面板加载桥的 /ping 页（**没有任何 fetch**，标题就是标记串）。
	// 这一步把"面板导航/标题读回"和"桥页面里的 fetch"彻底分开：
	//   G:1  -> 面板通道本身是好的，问题在 /bridge 页面
	//   G:0  -> 面板导航压根不工作（URL 被拦，或者那根本不是可用的 HTML 面板）
	// 同时分别试 localhost 和 127.0.0.1，验证"回环 IP 被拦"的说法。
	function panelPing(host, marker, tries, done) {
		var panel = bus.findPanel();
		if (!panel || typeof panel.SetURL !== "function") { done(false); return; }
		if (!panelOnScreen(panel)) { done(false); return; }
		var url = "http://" + host + ":" + BRIDGE_PORT + "/ping?m=" + marker;
		try { panel.SetURL(url); } catch (e) { done(false); return; }
		var deadline = nowSeconds() + 8;
		function poll() {
			var title = bus.readTitle();
			if (title && title.indexOf(marker) !== -1) { done(true); return; }
			if (nowSeconds() > deadline) {
				if (tries > 1) { panelPing(host, marker, tries - 1, done); return; }
				done(false);
				return;
			}
			try { $.Schedule(0.2, poll); } catch (e) { done(false); }
		}
		try { $.Schedule(0.2, poll); } catch (e) { done(false); }
	}

	function probePanelNavigation(done) {
		panelPing("localhost", "DLPINGL", 1, function (okLocal) {
			channel.pingLocal = okLocal;
			if (okLocal) {
				// 本地回环通了就够了，不用再折腾 IP 形式
				channel.pingIp = channel.pingIp === null ? false : channel.pingIp;
				done();
				return;
			}
			panelPing("127.0.0.1", "DLPINGI", 1, function (okIp) {
				channel.pingIp = okIp;
				done();
			});
		});
	}

	function probeHttpChannel() {
		if (channel.mode !== null) return channel.mode === "http";
		var hasFn = false;
		try { hasFn = typeof $.AsyncWebRequest === "function"; } catch (e) {}
		if (!hasFn) {
			channel.mode = imageChannelAvailable() ? "image" : "panel";
			channel.probeError = "no_fn";
			return false;
		}
		var url = BRIDGE_BASE + "/api/v1/health";
		// 形态 1：现代 API，返回 Promise<string>
		try {
			var probe = $.AsyncWebRequest(url, { type: "GET", timeout: 3000 });
			if (probe && typeof probe.then === "function") {
				channel.mode = "http";
				channel.httpStyle = "promise";
				try { probe.then(function () {}, function () {}); } catch (e) {}
				return true;
			}
			// 形态 2：旧 API，返回一个带 SendRequest 的请求对象
			if (probe && typeof probe.SendRequest === "function") {
				channel.mode = "http";
				channel.httpStyle = "send";
				return true;
			}
			channel.probeError = "no_promise_no_sendrequest";
		} catch (e) {
			// 典型：AsyncWebRequest has been removed（函数在但一调就抛）
			channel.probeError = "threw:" + e;
			try {
				var retry = $.AsyncWebRequest(url);
				if (retry && typeof retry.SendRequest === "function") {
					channel.mode = "http";
					channel.httpStyle = "send";
					return true;
				}
				channel.probeError += "|retry_none";
			} catch (e2) {
				channel.probeError += "|retry_threw";
			}
		}
		channel.mode = imageChannelAvailable() ? "image" : "panel";
		return false;
	}

	function imageChannelAvailable() {
		return typeof $.CreatePanel === "function" && typeof $.RegisterEventHandler === "function";
	}

	// PNG 尺寸通道：采用 16px 大步长（4bit × 4bit = 1 字节/图）+ 160×240 实测自校准，
	// 免疫任意分辨率（480p ~ 8K、带鱼屏、任意窗口缩放）与取整误差，并自动兼容 localhost / 127.0.0.1。
	var imageChannel = {
		host: null, slots: [], probeSlot: null, ready: false, fields: null, mode: "q16",
		unitX: 16, unitY: 16, calibratedSig: "", baseIndex: 0, portIndex: 0, lastProbe: "", lastError: "",
		nonce: 0, layoutGrace: 0.05, cleanSuccesses: 0, tickerActive: false,
		session: "i" + (Date.now() % 1679616).toString(36) + Math.floor(Math.random() * 46656).toString(36),
		crcTable: null,

		baseUrl: function () {
			var host = this.baseIndex === 1 ? "127.0.0.1" : BRIDGE_HOST;
			var port = BRIDGE_PORTS[this.portIndex] || BRIDGE_PORT;
			return "http://" + host + ":" + port;
		},

		scaleSig: function () {
			var p = (this.probeSlot && isValid(this.probeSlot.panel))
				? this.probeSlot.panel
				: (this.slots.length ? this.slots[0].panel : this.host);
			if (!isValid(p)) p = this.host;
			if (!isValid(p)) return "";
			var sx = typeof p.actualuiscale_x === "function" ? Number(p.actualuiscale_x()) : Number(p.actualuiscale_x || 0);
			var sy = typeof p.actualuiscale_y === "function" ? Number(p.actualuiscale_y()) : Number(p.actualuiscale_y || 0);
			var hp = this.host;
			var hw = isValid(hp) ? Number(hp.actuallayoutwidth || 0) : 0;
			var hh = isValid(hp) ? Number(hp.actuallayoutheight || 0) : 0;
			if (!isFinite(sx)) sx = 0;
			if (!isFinite(sy)) sy = 0;
			if (!isFinite(hw)) hw = 0;
			if (!isFinite(hh)) hh = 0;
			return Math.round(sx * 1000) + ":" + Math.round(sy * 1000) + ":" + Math.round(hw) + ":" + Math.round(hh);
		},

		ensureHost: function () {
			if (isValid(this.host)) return;
			var root = $.GetContextPanel(), parent = root;
			var scope = isValid(root.FindChildTraverse("ChatInput")) ? "chat" : "topbar";
			for (var depth = 0; depth < 16; depth++) {
				var pid = "";
				try { pid = String(parent.id || ""); } catch (e) {}
				// 对局 HUD 给两个队伍分别创建气泡布局；每队只复用自己的面板。
				if (scope === "topbar" && (pid === "Team1Chat" || pid === "Team2Chat")) {
					scope = pid;
				}
				// 大厅/主界面与对局 HUD 若同时挂载聊天窗，隔离各自宿主避免相互抢占。
				if (scope === "chat") {
					if (/Dashboard|MainMenu|Lobby|Hideout/i.test(pid)) scope = "chat_dash";
					else if (pid === "Hud") scope = "chat_hud";
				}
				var next = call0(parent, "GetParent");
				if (!isValid(next) || next === parent) break;
				parent = next;
			}
			// Reuse a fixed host when the same layout is rebuilt; old callbacks check its owner token.
			var hostId = "DLChatImageHost_" + scope;
			var host = parent.FindChildTraverse(hostId);
			if (!isValid(host)) host = $.CreatePanel("Panel", parent, hostId);
			host.SetAttributeString("tongyi-image-owner", this.session);
			host.AddClass("DLChatImageHost");
			host.style.width = "300px"; host.style.height = "300px";
			host.style.opacity = "0.01"; host.style.position = "0px 0px 0px";
			host.style.flowChildren = "none"; host.style.ignoreParentFlow = "true";
			host.hittest = false; host.hittestchildren = false;
			this.host = host; this.slots = []; this.probeSlot = null; this.ready = false; this.calibratedSig = "";
			var self = this;
			function makeSlot(slotId) {
				var image = host.FindChildTraverse(slotId);
				if (!isValid(image)) image = $.CreatePanel("Image", host, slotId);
				image.AddClass("DLChatImageSlot");
				image.style.width = "fit-children"; image.style.height = "fit-children";
				image.style.ignoreParentFlow = "true"; image.hittest = false;
				var slot = { panel: image, generation: 0, request: null };
				$.RegisterEventHandler("ImageLoaded", image, function () {
					if (!self.ownsHost() || !slot.request) return;
					var req = slot.request;
					req.loaded = true;
					req.notBefore = nowSeconds() + self.layoutGrace;
					req.stable = null;
					if (req.onLoaded && !req.notifiedLoaded) {
						req.notifiedLoaded = true;
						try { req.onLoaded(); } catch (e) {}
					}
					// start.png 只需确认 HTTP 200 PNG 到达即可开始等待结果，无需再白等尺寸布局。
					if (req.ackOnly) {
						self.finishSlot(slot, null, null);
					}
				});
				$.RegisterEventHandler("ImageFailedLoad", image, function () {
					if (self.ownsHost() && slot.request) self.finishSlot(slot, "image_load_failed");
				});
				return slot;
			}
			// 专用校准槽：永远只加载 160x240 的 probe.png，避免重校准时误读残留数据包尺寸。
			this.probeSlot = makeSlot(hostId + "_probe");
			for (var i = 0; i < IMAGE_POOL_SIZE; i++) {
				this.slots.push(makeSlot(hostId + "_" + i));
			}
		},

		reclaimIfVisible: function () {
			if (!isValid(this.host) || this.ownsHost()) return;
			var root = null;
			try { root = $.GetContextPanel(); } catch (e) {}
			if (isValid(root) && panelOnScreen(root)) {
				this.host.SetAttributeString("tongyi-image-owner", this.session);
				this.ready = false;
				this.calibratedSig = "";
			}
		},

		ownsHost: function () {
			return isValid(this.host) && this.host.GetAttributeString("tongyi-image-owner", "") === this.session;
		},

		finishSlot: function (slot, error, value) {
			var req = slot.request;
			if (!req) return;
			slot.request = null;
			req.done(error, value);
		},

		hasActiveRequests: function () {
			if (this.probeSlot && this.probeSlot.request) return true;
			for (var i = 0; i < this.slots.length; i++) {
				if (this.slots[i] && this.slots[i].request) return true;
			}
			return false;
		},

		pollSlot: function (slot, now) {
			var req = slot.request;
			if (!req) return;
			if (!this.ownsHost()) { this.finishSlot(slot, "image_owner_changed"); return; }
			if (now >= req.deadline) { this.finishSlot(slot, "image_timeout"); return; }
			if (req.ackOnly || !req.loaded || now < req.notBefore) return;
			var fields = req.fields;
			var expected = req.expected;
			var candidates = fields ? [fields] : [
				["contentwidth", "contentheight"], ["desiredlayoutwidth", "desiredlayoutheight"],
				["actuallayoutwidth", "actuallayoutheight"]
			];
			for (var f = 0; f < candidates.length; f++) {
				var w = Number(slot.panel[candidates[f][0]]), h = Number(slot.panel[candidates[f][1]]);
				if (!isFinite(w) || !isFinite(h) || w < 1 || h < 1) continue;
				if (expected === "probe") {
					var ux = w / 10, uy = h / 15, ratio = ux / uy;
					if (ux >= 4 && ux <= 128 && uy >= 4 && uy <= 128 && ratio >= 0.5 && ratio <= 2.0) {
						var qKey = "q16:" + candidates[f].join(":") + ":" + Math.round(w * 10) + ":" + Math.round(h * 10);
						if (req.stable === qKey) {
							this.fields = candidates[f]; this.mode = "q16";
							this.unitX = ux; this.unitY = uy;
							this.calibratedSig = this.scaleSig();
							this.lastProbe = Math.round(w) + "x" + Math.round(h);
							this.finishSlot(slot, null, null); return;
						}
						req.stable = qKey;
						break;
					}
					// 兼容旧版未更新桥在 1080p 下回传 17x29 探针
					if (Math.abs(w - 17) <= 0.01 && Math.abs(h - 29) <= 0.01) {
						var lKey = "legacy:" + candidates[f].join(":") + ":17:29";
						if (req.stable === lKey) {
							this.fields = candidates[f]; this.mode = "legacy";
							this.unitX = 1; this.unitY = 1;
							this.calibratedSig = this.scaleSig();
							this.lastProbe = "17x29";
							this.finishSlot(slot, null, null); return;
						}
						req.stable = lKey;
						break;
					}
					continue;
				}
				if (this.mode === "q16") {
					var gx = Math.round(w / this.unitX), gy = Math.round(h / this.unitY);
					if (gx < 1 || gx > 16 || gy < 1 || gy > 16) continue;
					if (Math.abs(w - gx * this.unitX) > this.unitX * 0.42 ||
						Math.abs(h - gy * this.unitY) > this.unitY * 0.42) continue;
					if (expected && (gx !== expected[0] || gy !== expected[1])) continue;
					var gKey = candidates[f].join(":") + ":" + gx + ":" + gy;
					if (req.stable === gKey) {
						this.finishSlot(slot, null, ((gx - 1) << 4) | (gy - 1)); return;
					}
					req.stable = gKey;
					break;
				}
				if (w > 256 || h > 256 ||
					Math.abs(w - Math.round(w)) > 0.01 || Math.abs(h - Math.round(h)) > 0.01) continue;
				w = Math.round(w); h = Math.round(h);
				if (expected && (w !== expected[0] || h !== expected[1])) continue;
				var key = candidates[f].join(":") + ":" + w + ":" + h;
				if (req.stable === key) {
					if (!fields) this.fields = candidates[f];
					this.finishSlot(slot, null, [w - 1, h - 1]); return;
				}
				req.stable = key;
				break;
			}
		},

		// 整个上下文共用单一 25Hz 轮询器，取代旧版 64 路独立 50Hz 定时器，空闲时自动停表。
		ensureTicker: function () {
			if (this.tickerActive) return;
			this.tickerActive = true;
			var self = this;
			function tick() {
				var now = nowSeconds();
				if (self.probeSlot && self.probeSlot.request) self.pollSlot(self.probeSlot, now);
				for (var i = 0; i < self.slots.length; i++) {
					var s = self.slots[i];
					if (s && s.request) self.pollSlot(s, now);
				}
				if (self.hasActiveRequests()) {
					$.Schedule(IMAGE_POLL_SECONDS, tick);
				} else {
					self.tickerActive = false;
				}
			}
			$.Schedule(IMAGE_POLL_SECONDS, tick);
		},

		load: function (slot, url, deadline, fields, expected, done, onLoaded) {
			slot.generation += 1;
			var ackOnly = expected === "ack";
			slot.request = {
				loaded: false, stable: null, deadline: deadline, done: done,
				fields: fields || null, expected: expected || null,
				ackOnly: ackOnly, onLoaded: onLoaded || null, notifiedLoaded: false
			};
			try {
				slot.panel.SetImage(url + (url.indexOf("?") === -1 ? "?" : "&") + "nonce=" + (++this.nonce) + "-" + this.session);
				this.ensureTicker();
			} catch (e) { this.finishSlot(slot, "image_request_failed"); }
		},

		crc32: function (bytes) {
			if (!this.crcTable) {
				this.crcTable = [];
				for (var n = 0; n < 256; n++) {
					var c = n;
					for (var k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
					this.crcTable[n] = c >>> 0;
				}
			}
			var crc = 0xffffffff;
			for (var i = 0; i < bytes.length; i++) crc = this.crcTable[(crc ^ bytes[i]) & 255] ^ (crc >>> 8);
			return (crc ^ 0xffffffff) >>> 0;
		},

		unpack: function (packed, rawLength) {
			var out = [], at = 0;
			while (at < packed.length) {
				var token = packed[at++], count, distance;
				if (token < 128) {
					count = token + 1;
					if (at + count > packed.length || out.length + count > rawLength) throw new Error("image_bad_frame");
					while (count--) out.push(packed[at++]);
				} else {
					count = (token & 127) + 3;
					if (at + 2 > packed.length) throw new Error("image_bad_frame");
					distance = packed[at++] | (packed[at++] << 8);
					if (!distance || distance > out.length || out.length + count > rawLength) throw new Error("image_bad_frame");
					while (count--) out.push(out[out.length - distance]);
				}
			}
			if (out.length !== rawLength) throw new Error("image_bad_frame");
			return out;
		},

		send: function (job, done) {
			var self = this, finished = false, retry = 0, frameGeneration = 0;
			var deadline = nowSeconds() + (job.timeout || REQUEST_TIMEOUT);
			function finish(result) {
				if (finished) return;
				finished = true;
				if (self.probeSlot) self.probeSlot.request = null;
				for (var i = 0; i < self.slots.length; i++) self.slots[i].request = null;
				done(result);
			}
			function fail(error) {
				var err = String(error);
				if (err === "image_timeout") self.ready = false;
				self.cleanSuccesses = 0;
				self.lastError = err;
				finish({ ok: false, error: err });
			}
			try { this.ensureHost(); this.reclaimIfVisible(); } catch (e) { fail("image_unavailable"); return; }
			$.Schedule(job.timeout || REQUEST_TIMEOUT, function () { fail("image_timeout"); });
			function calibrate(after) {
				var sigNow = self.scaleSig();
				if (self.ready && sigNow === self.calibratedSig) { after(); return; }
				self.ready = false;
				// 正常情况永远先试当前锁定的 (port, host) —— 99.9% 无端口冲突时 0 额外开销；
				// 只有本端口双主机都失败时才顺延探测备选端口（8791 -> 8792 -> 8793）。
				var candidates = [];
				var curP = self.portIndex;
				var curH = self.baseIndex;
				candidates.push([curP, curH]);
				candidates.push([curP, curH === 0 ? 1 : 0]);
				for (var pi = 0; pi < BRIDGE_PORTS.length; pi++) {
					if (pi === curP) continue;
					candidates.push([pi, 0]);
					candidates.push([pi, 1]);
				}
				var candIdx = 0;
				var pSlot = self.probeSlot || self.slots[0];
				function attemptProbe() {
					var pair = candidates[candIdx];
					var candPortIdx = pair[0];
					var candHostIdx = pair[1];
					var host = candHostIdx === 1 ? "127.0.0.1" : BRIDGE_HOST;
					var port = BRIDGE_PORTS[candPortIdx] || BRIDGE_PORT;
					var remaining = deadline - nowSeconds();
					var left = candidates.length - candIdx;
					var probeDeadline = (candIdx < candidates.length - 1 && remaining > 3)
						? (nowSeconds() + Math.min(2.5, remaining / left))
						: deadline;
					self.load(pSlot, "http://" + host + ":" + port + "/ipc/probe.png?fmt=q16", probeDeadline, null, "probe", function (error) {
						if (finished) return;
						if (error) {
							if (candIdx + 1 < candidates.length && nowSeconds() + 1 < deadline) {
								candIdx += 1;
								attemptProbe();
								return;
							}
							fail(error); return;
						}
						self.portIndex = candPortIdx;
						self.baseIndex = candHostIdx;
						BRIDGE_PORT = port;
						BRIDGE_BASE = "http://" + BRIDGE_HOST + ":" + BRIDGE_PORT;
						self.lastError = "";
						self.ready = true; after();
					});
				}
				attemptProbe();
			}
			function readParts(first, count, after, onError, waitReadyOnFirst) {
				var items = [], next = 0, completed = 0, frameToken = frameGeneration, fanned = !waitReadyOnFirst;
				var fmtQuery = self.mode === "q16" ? "&fmt=q16" : "";
				function finishBytes() {
					var bytes = [];
					if (self.mode === "q16") {
						for (var j = 0; j < items.length; j++) bytes.push(items[j]);
					} else {
						for (var j = 0; j < items.length; j++) { bytes.push(items[j][0]); bytes.push(items[j][1]); }
					}
					after(bytes);
				}
				// 按小波平摊 SetImage（每波最多 8 张、间隔 20ms），避免单帧砸入几十次 GPU 纹理上传引发画面撕裂。
				function launchWave(slotList, startAt) {
					if (finished || frameToken !== frameGeneration) return;
					var end = Math.min(slotList.length, startAt + IMAGE_WAVE_SIZE);
					for (var wi = startAt; wi < end && next < count; wi++) {
						one(slotList[wi], next++, 0);
					}
					if (end < slotList.length && next < count) {
						$.Schedule(IMAGE_WAVE_DELAY, function () { launchWave(slotList, end); });
					}
				}
				function fanOutRest() {
					if (fanned || finished || frameToken !== frameGeneration) return;
					fanned = true;
					launchWave(self.slots.slice(1), 0);
				}
				function one(slot, partIndex, failures) {
					if (finished || frameToken !== frameGeneration) return;
					var url = self.baseUrl() + "/ipc/read.png?id=" + enc(job.id) + "&part=" + (first + partIndex) + fmtQuery;
					var loadedCb = (waitReadyOnFirst && partIndex === 0) ? fanOutRest : null;
					self.load(slot, url, deadline, self.fields, null, function (error, value) {
						if (finished || frameToken !== frameGeneration) return;
						if (error) {
							// 帧头 part=0 在后端仍在翻译时回 425：单槽 60ms 快探测，不空打 12 路；数据段错误有界重试。
							var retryWait = (first === 0 && partIndex === 0) ? 0.06 : 0.12;
							if (error === "image_load_failed" && nowSeconds() + retryWait < deadline && (first === 0 || failures < 2)) {
								$.Schedule(retryWait, function () { one(slot, partIndex, failures + 1); }); return;
							}
							if (onError && error !== "image_timeout" && error !== "image_owner_changed") onError(error);
							else fail(error);
							return;
						}
						items[partIndex] = value; completed++;
						if (completed === count) {
							finishBytes(); return;
						}
						if (fanned && next < count) one(slot, next++, 0);
					}, loadedCb);
				}
				if (waitReadyOnFirst && count > 0) {
					one(self.slots[0], next++, 0);
				} else {
					launchWave(self.slots, 0);
				}
			}
			function frameError(error) {
				self.cleanSuccesses = 0;
				if (retry++ === 0 && nowSeconds() + 1 < deadline) {
					frameGeneration++;
					for (var i = 0; i < self.slots.length; i++) self.slots[i].request = null;
					// Slow layouts or resolution changes recalibrate cleanly before retrying once.
					self.layoutGrace = 0.6;
					self.ready = false; calibrate(readFrame); return;
				}
				fail(error);
			}
			function readFrame() {
				if (finished) return;
				frameGeneration++;
				var headerParts = self.mode === "q16" ? 12 : 6;
				readParts(0, headerParts, function (header) {
					if (header[0] !== 84 || header[1] !== 89 || header[2] !== 73 || header[3] !== 49) {
						frameError("image_bad_frame"); return;
					}
					var packedLength = header[4] | (header[5] << 8), rawLength = header[6] | (header[7] << 8);
					var crc = (header[8] | (header[9] << 8) | (header[10] << 16) | (header[11] << 24)) >>> 0;
					if (!packedLength || packedLength > 8256 || !rawLength || rawLength > 8192) {
						frameError("image_bad_frame"); return;
					}
					var bodyParts = self.mode === "q16" ? packedLength : Math.ceil(packedLength / 2);
					readParts(headerParts, bodyParts, function (bytes) {
						try {
							var raw = self.unpack(bytes.slice(0, packedLength), rawLength);
							if (self.crc32(raw) !== crc) throw new Error("image_bad_crc");
							var escaped = "";
							for (var i = 0; i < raw.length; i++) escaped += "%" + ("0" + raw[i].toString(16)).slice(-2);
							var envelope = JSON.parse(decodeURIComponent(escaped));
							if (envelope.id !== job.id || !envelope.result || typeof envelope.result.ok !== "boolean") {
								throw new Error("image_bad_identity");
							}
							self.lastError = "";
							if (retry === 0) {
								self.cleanSuccesses += 1;
								// 连续两次无重试成功后恢复快速等待期（50ms），避免偶发抖动永久拖慢整局。
								if (self.cleanSuccesses >= 2 && self.layoutGrace > 0.05) {
									self.layoutGrace = 0.05;
								}
							}
							finish(envelope.result);
						} catch (e) { frameError(e.message || "image_bad_frame"); }
					}, frameError, false);
				}, frameError, true);
			}
			calibrate(function () {
				var fmtQuery = self.mode === "q16" ? "&fmt=q16" : "";
				var url = self.baseUrl() + "/ipc/start.png?id=" + enc(job.id) + "&op=" + enc(job.op)
					+ "&d=" + enc(JSON.stringify(job.payload || {})) + fmtQuery;
				function start(attempt) {
					if (finished) return;
					// start.png 只需确认 HTTP 200 PNG 到达即可（ack），省去整整一轮 150~250ms 布局等待。
					self.load(self.slots[0], url, deadline, self.fields, "ack", function (error) {
						if (finished) return;
						if (error) {
							if (attempt < 2 && error === "image_load_failed") { $.Schedule(0.12, function () { start(attempt + 1); }); return; }
							// 分辨率切换或桥重连/换端口时允许下次请求重新自校准
							if (error === "image_timeout" || error === "image_load_failed") self.ready = false;
							fail(error); return;
						}
						readFrame();
					});
				}
				start(0);
			});
		}
	};

	// ---------------------------------------------------------------- 传输层
	// 串行队列 + 唯一请求 id：title 是单槽通道，靠 id 前缀区分"这是谁的响应"，
	// 迟到的旧响应因为 id 不同会被直接丢弃，不会串台。
	// 部分带版本心跳的旧桥会在图片入口拒绝带下划线的批量操作。
	// 图片通道已完成有限次重试，这时应按原顺序逐条重发。
	function batchUnavailable(err) {
		return err === "ipc_bad_op" || err === "not_found" || err === "image_load_failed";
	}

	var bus = {
		panel: null,
		seq: 0,
		inflight: null,
		queue: [],
		bridgeUp: false,
		consecutiveFailures: 0,
		firstDone: false,
		keySet: null,
		backendError: "",
		bridgeVersion: "",
		settingsRev: 0,
		batchSupported: true,
		deferPumpDepth: 0,

		findPanel: function () {
			if (isValid(this.panel)) return this.panel;
			var root = null;
			try { root = $.GetContextPanel(); } catch (e) { return null; }
			var found = null;
			try { found = root.FindChildTraverse("DLChatBridge"); } catch (e) {}
			if (!found) found = findByClass(root, "DLChatBridge");
			if (found) this.panel = found;
			return found;
		},

		readTitle: function () {
			// 三个来源合起来看：面板事件（主） + panel.title + 属性回读（兜底）
			var parts = [];
			if (channel.lastEventText) parts.push(channel.lastEventText);
			var p = this.panel;
			if (isValid(p)) {
				try { var t = p.title; if (typeof t === "string" && t) parts.push(t); } catch (e) {}
				try {
					var a = p.GetAttributeString("title", "");
					if (a) parts.push(a);
				} catch (e) {}
			}
			return parts.join(" ");
		},

		// 面板事件来了：先看有没有我们要的响应，再交给等着的请求去判定
		onPanelText: function (text) {
			var hay = String(text || "");
			if (hay.indexOf("lct-alive") !== -1) channel.pageAlive = true;
			var cur = this.inflight;
			if (!cur || !cur.panelMode || !cur.id) return;
			var marker = TITLE_PREFIX + cur.id;
			var idx = hay.indexOf(marker);
			if (idx === -1) return;
			var body = hay.substring(idx + marker.length);
			// 事件文本后面可能粘着别的字段，截到最后一个 } 为止
			var end = body.lastIndexOf("}");
			if (end !== -1) body = body.substring(0, end + 1);
			var data = parseLoose(body);
			if (!data) { channel.lastBadBody = body.substring(0, 120); }
			this.inflight = null;
			this.applyResult(cur, data || { ok: false, error: "event_bad_json" });
		},

		// 发一个请求：op 走桥的路由（translate / health / log ...），payload 是 JSON 对象。
		//
		// lane="fast" 是**插队**：队列严格串行（一次只有一个在途请求），而聊天行翻译
		// 会一次性排很多条。玩家按了触发键、或者点了「试翻/保存」，不该排在那些后面
		// 干等（6 条英文 ≈ 5 秒）—— 那是体感上最像"卡住"的地方。插队只改顺序，
		// 不改任何协议。
		send: function (op, payload, timeout, cb, lane) {
			var job = { op: op, payload: payload, cb: cb,
				timeout: timeout || REQUEST_TIMEOUT, lane: lane || "bg" };
			if (lane === "fast") {
				var at = 0;
				while (at < this.queue.length && this.queue[at].lane === "fast") at++;
				this.queue.splice(at, 0, job);
			} else {
				this.queue.push(job);
			}
			if (this.deferPumpDepth <= 0) this.pump();
		},

		// 只用来推诊断日志，不关心结果
		log: function (payload) {
			if (!DEBUG) return;
			this.send("log", payload, 8, null);
		},

		isBatchableIncoming: function (job) {
			return !!(this.batchSupported
				&& job && job.op === "translate" && job.lane !== "fast"
				&& job.payload && job.payload.compact === true
				&& job.payload.targetLanguage === "incoming"
				&& typeof job.payload.text === "string"
				&& job.payload.text.length > 0 && job.payload.text.length <= 240);
		},

		takeNextJob: function (allowBatch) {
			if (!allowBatch || !this.isBatchableIncoming(this.queue[0])) {
				return this.queue.shift();
			}
			var grouped = [];
			var keep = [];
			var totalChars = 0;
			var stopped = false;
			for (var i = 0; i < this.queue.length; i++) {
				var item = this.queue[i];
				if (!stopped && grouped.length < BATCH_MAX && this.isBatchableIncoming(item)
					&& totalChars + item.payload.text.length <= BATCH_TEXT_LIMIT) {
					grouped.push(item);
					totalChars += item.payload.text.length;
				} else {
					if (item && item.lane === "fast") stopped = true;
					keep.push(item);
				}
			}
			if (grouped.length < 2) {
				return this.queue.shift();
			}
			this.queue = keep;
			var self = this;
			var texts = [];
			var maxTimeout = REQUEST_TIMEOUT;
			for (var k = 0; k < grouped.length; k++) {
				texts.push(grouped[k].payload.text);
				if ((grouped[k].timeout || REQUEST_TIMEOUT) > maxTimeout) {
					maxTimeout = grouped[k].timeout;
				}
			}
			return {
				op: "translate_batch",
				payload: {
					texts: texts,
					sourceLanguage: "auto",
					targetLanguage: "incoming",
					compact: true
				},
				timeout: maxTimeout,
				lane: "bg",
				grouped: grouped,
				cb: function (res) {
					// 兼容旧版桥（尚未支持 translate_batch）：自动降级为单条 translate 重排
					var e = String((res && res.error) || "");
					if (res && !res.ok && batchUnavailable(e)) {
						self.batchSupported = false;
						for (var r = grouped.length - 1; r >= 0; r--) {
							self.queue.unshift(grouped[r]);
						}
						return;
					}
					var items = (res && res.ok && res.results && typeof res.results.length === "number")
						? res.results : null;
					for (var m = 0; m < grouped.length; m++) {
						var oneRes = items ? (items[m] || { ok: false, error: "batch_missing_item" }) : res;
						if (grouped[m].cb) {
							try { grouped[m].cb(oneRes); }
							catch (e) {
								try { $.Msg("[dlchat] batch callback failed: " + e + "\n"); } catch (e2) {}
							}
						}
					}
				}
			};
		},

		pump: function () {
			if (this.inflight || !this.queue.length) return;
			if (probeHttpChannel()) {
				this.sendViaHttp(this.takeNextJob(true));
				return;
			}
			if (channel.mode === "image") {
				this.sendViaImage(this.takeNextJob(true));
				return;
			}
			var job = this.queue[0];
			var panel = this.findPanel();
			if (!panel || typeof panel.SetURL !== "function") {
				this.queue.shift();
				if (job.cb) job.cb({ ok: false, error: "no_bridge_panel" });
				return;
			}
			this.queue.shift();
			this.sendViaPanel(job, panel);
		},

		sendViaImage: function (job) {
			var self = this;
			job.id = imageChannel.session + "-" + (++this.seq);
			this.inflight = job;
			function settle(result) {
				if (self.inflight !== job) return;
				self.inflight = null;
				self.applyResult(job, result);
			}
			try { imageChannel.send(job, settle); }
			catch (e) { settle({ ok: false, error: "image_unavailable" }); }
		},

		// ---- 通道 1：引擎 HTTP 直连（每条请求独立，最可靠）----
		sendViaHttp: function (job) {
			var body = job.payload ? JSON.stringify(job.payload) : "{}";
			var url = BRIDGE_BASE + "/api/v1/" + job.op + "?d=" + enc(body);
			var self = this;
			var settle = function (result) {
				if (self.inflight !== job) return;      // 已超时处理过
				self.inflight = null;
				self.applyResult(job, result);
			};
			var parse = function (resp) {
				if (resp && typeof resp === "object") return resp;   // 引擎直接给了对象
				var data = parseLoose(String(resp));                 // 允许被截断的回执
				return data || { ok: false, error: "http_bad_json" };
			};
			this.inflight = job;
			try {
				$.Schedule((job.timeout || REQUEST_TIMEOUT) + 5, function () {
					settle({ ok: false, error: "http_timeout" });
				});
			} catch (e) {}
			try {
				var req = $.AsyncWebRequest(url, {
					type: "GET", timeout: (job.timeout || REQUEST_TIMEOUT) * 1000
				});
				if (req && typeof req.SendRequest === "function") {
					req.SendRequest(function (status, resp) {
						settle(parse(resp !== undefined ? resp : status));
					});
					return;
				}
				if (req && typeof req.then === "function") {
					req.then(function (resp) { settle(parse(resp)); },
						function (err) {
							settle({ ok: false, error: "http_failed:" + (err && err.message ? err.message : err) });
						});
					return;
				}
				// 启动时探测到的是"回调形态"，就按那个形态发
				if (channel.httpStyle === "cb" && channel.cbShape) {
					this.callWithCallback(channel.cbShape, url, job, settle, parse);
					return;
				}
				channel.mode = imageChannelAvailable() ? "image" : "panel";
				channel.probeError = "no_promise_at_call";
				settle({ ok: false, error: "http_no_promise" });
			} catch (e) {
				channel.mode = imageChannelAvailable() ? "image" : "panel";
				channel.probeError = "call_threw:" + e;
				settle({ ok: false, error: "http_threw" });
			}
		},

		// 按探测到的签名形态发请求（每种形态的回调被触发过才走这里）
		callWithCallback: function (shape, url, job, settle, parse) {
			var timeout = (job.timeout || REQUEST_TIMEOUT) * 1000;
			var cb = function (a, b) {
				var cand = (typeof a === "string") ? a : (typeof b === "string" ? b : a);
				settle(parse(cand));
			};
			try {
				if (shape === "cb2") $.AsyncWebRequest(url, cb);
				else if (shape === "optcb") $.AsyncWebRequest(url, { type: "GET", timeout: timeout }, cb);
				else if (shape === "inner") {
					$.AsyncWebRequest(url, { type: "GET", timeout: timeout,
						success: cb, onload: cb, callback: cb });
				} else if (shape === "obj") {
					$.AsyncWebRequest({ url: url, type: "GET", timeout: timeout }, cb);
				} else {
					settle({ ok: false, error: "cb_shape_unknown" });
				}
			} catch (e) {
				settle({ ok: false, error: "cb_threw:" + e });
			}
		},

		// ---- 通道 2：HTML 面板 + document.title（兜底）----
		sendViaPanel: function (job, panel) {
			// 早期版本在这里有一道"面板没显示就不导航"的闸门：出发点是想避免把面板
			// 弄成死面板，但它会把任务无限推回队首 -> 整个传输层卡死（游戏里表现为
			// 状态行永远停在"读取设置…"）。那是个基于猜测的优化，撤掉：直接导航，
			// 失败就按超时处理，至少不会卡住队列。
			this.seq += 1;
			var id = "d" + this.seq;
			var body = job.payload ? JSON.stringify(job.payload) : "";
			// 把我们的超时也告诉页面：页面自己默认 8 秒就放弃，而冷启动的一次
			// 翻译可能就要 6-8 秒（游戏占着 GPU 时更久），回执会变成 bridge_timeout
			var ms = Math.min(Math.round((job.timeout || REQUEST_TIMEOUT) * 1000), 120000);
			var url = BRIDGE_BASE + "/bridge?id=" + id + "&op=" + job.op
				+ "&timeoutMs=" + ms + "&d=" + enc(body) + "&_=" + this.seq;
			var timeout = this.firstDone ? job.timeout : Math.max(job.timeout, FIRST_TIMEOUT);
			job.id = id;
			job.deadline = nowSeconds() + timeout;
			job.panelMode = true;
			this.inflight = job;
			channel.navCount += 1;

			// 导航：SetURL 优先，然后确认面板真的收下了地址（回读 src / url）。
			// 收不下就换别的写法试，并把结果记进诊断码，省得来回猜。
			var accepted = false;
			try {
				if (typeof panel.SetURL === "function") { panel.SetURL(url); accepted = true; }
			} catch (e) { channel.probeError = "seturl_threw:" + e; }
			try {
				if (!accepted && panel.url !== undefined) { panel.url = url; accepted = true; }
			} catch (e) {}
			try {
				if (!accepted && typeof panel.SetAttributeString === "function") {
					panel.SetAttributeString("src", url);
					accepted = true;
				}
			} catch (e) {}

			var readBack = "";
			try {
				if (typeof panel.GetAttributeString === "function") {
					readBack = String(panel.GetAttributeString("src", "") || "");
				}
			} catch (e) {}
			if (!readBack) { try { readBack = String(panel.url || ""); } catch (e) {} }
			channel.srcAccepted = (readBack.indexOf("/bridge?") !== -1) ? 1 : 0;

			if (!accepted) {
				this.inflight = null;
				this.applyResult(job, { ok: false, error: "seturl_failed:no_method" });
				return;
			}
			var self = this;
			// poll 依赖面板定时器持续运行；单独留一个看门狗，防止轮询中断后队列卡死。
			// 以真正开始导航为起点计时，排队等待不算进单请求超时。
			try { $.Schedule(timeout + 0.5, function () { self.timeoutPanel(job); }); } catch (e) {}
			try { $.Schedule(TITLE_POLL_SECONDS, function () { self.poll(); }); } catch (e) {}
		},

		timeoutPanel: function (job) {
			if (this.inflight !== job) return;        // 已收到结果或已由 poll 判超时
			this.inflight = null;
			if (!channel.pageAlive) {
				channel.panelDead = true;
				this.panel = null;
			}
			this.applyResult(job, {
				ok: false,
				error: channel.pageAlive ? "timeout_no_response" : "timeout_no_page"
			});
		},

		poll: function () {
			var cur = this.inflight;
			if (!cur || !cur.panelMode) return;
			var title = this.readTitle();
			channel.titleKind = title ? "s" : "n";
			if (title) {
				if (title.indexOf("lct-alive") === 0) channel.pageAlive = true;
				var prefix = TITLE_PREFIX + cur.id;
				var at = title.indexOf(prefix);
				if (at !== -1) {
					var data = parseLoose(title.substring(at + prefix.length));
					this.inflight = null;
					this.applyResult(cur, data || { ok: false, error: "bad_json" });
					return;
				}
			}
			if (nowSeconds() > cur.deadline) {
				this.timeoutPanel(cur);
				return;
			}
			var self = this;
			try { $.Schedule(TITLE_POLL_SECONDS, function () { self.poll(); }); } catch (e) {}
		},

		// 统一的收尾：更新桥状态 + 回调 + 跑下一个
		applyResult: function (job, result) {
			this.firstDone = true;
			var err = String((result && result.error) || "");
			var isTransportErr = /timeout|seturl|no_bridge_panel|http_failed|http_threw|image_/.test(err);
			var isBatchFallback = job.op === "translate_batch" && batchUnavailable(err);
			if (result && (result.bv || result.bridgeVersion)) {
				this.bridgeVersion = String(result.bv || result.bridgeVersion);
			} else if (job.op === "health" && result && result.ok && !this.bridgeVersion) {
				// 旧版桥（<=0.4.2）心跳不带 bv：提前关闭批量接口，平滑退回单条翻译
				this.batchSupported = false;
			}
			if (result && typeof result.r === "number" && result.r > 0) {
				// 术语开关或模型变更时，目标语可能不变，旧译文仍需失效。
				if (this.settingsRev !== result.r) cacheClear();
				this.settingsRev = result.r;
			}
			if (result && typeof result.keySet === "boolean") {
				var prevKeySet = this.keySet;
				this.keySet = result.keySet;
				if (result.keySet && (prevKeySet === false || /Key|密钥|模型/.test(this.backendError))) {
					this.backendError = "";
				}
			}
			if (result && result.ok) {
				this.consecutiveFailures = 0;
				this.bridgeUp = true;
				if (job.op === "translate" || job.op === "settings") {
					this.backendError = "";
				} else if (job.op === "translate_batch" && result.results && result.results.length) {
					var anyOk = false, firstErr = "";
					for (var bi = 0; bi < result.results.length; bi++) {
						var it = result.results[bi];
						if (it && it.ok) anyOk = true;
						else if (it && it.error && !firstErr) firstErr = String(it.error);
					}
					if (anyOk) this.backendError = "";
					else if (firstErr) this.backendError = firstErr;
				}
			} else if (isBatchFallback) {
				// 旧桥不认识批量接口：降级单条重发，不计为故障
				this.consecutiveFailures = 0;
				this.bridgeUp = true;
			} else if (job.op === "health" || isTransportErr) {
				this.consecutiveFailures += 1;
			} else if (job.op === "translate" || job.op === "translate_batch") {
				// 桥在线但云端/后端报错（401 Key 错、402 欠费、429 限流、代理连不上等）：
				// 状态灯切黄灯提醒，避免继续亮“假绿灯”误导玩家。
				this.backendError = err || "translate_failed";
			}
			if (this.consecutiveFailures >= 2) this.bridgeUp = false;
			// 每次响应（含每 15s 的 health 心跳）都可能带着最新渲染提示，自动热同步
			applyHints(result);
			updateDot();
			if (job.cb) {
				// 回调里出错不能把整条队列带走：之前这里裸调，回调一抛异常
				// pump 就再也不会被排上，后面所有翻译全部静默停摆。
				try { job.cb(result); }
				catch (e) {
					try { $.Msg("[dlchat] callback failed: " + e + "\n"); } catch (e2) {}
					log("callback_failed:" + job.op, { error: String(e) });
				}
			}
			var self = this;
			try { $.Schedule(0.01, function () { self.pump(); }); } catch (e) {}
		}
	};

	function log(msg, extra) {
		bus.log({ msg: String(msg), mod: MOD_TAG, extra: extra || null });
	}

	// 宽松解析：标题通道有长度上限，响应可能被截断。
	// 截断时 JSON.parse 会失败，但"操作到底成没成"往往能从 `"ok":true` 看出来 ——
	// 这种情况返回 {ok:true, partial:true}，让界面提示"已生效（回执不完整）"，
	// 而不是把一次成功的保存报成失败。根治办法仍是不发大包（桥侧已改成小回执）。
	function parseLoose(text) {
		var body = String(text || "").replace(/^\s+|\s+$/g, "");
		if (body.charAt(0) !== "{") {
			var start = body.indexOf("{");
			if (start === -1) return null;
			body = body.substring(start);
		}
		try { return JSON.parse(body); } catch (e) {}
		// 退一步：按最后一个 } 截断再试
		var cut = body.lastIndexOf("}");
		if (cut > 0) {
			try { return JSON.parse(body.substring(0, cut + 1)); } catch (e) {}
		}
		if (/"ok"\s*:\s*true/.test(body)) return { ok: true, partial: true };
		if (/"ok"\s*:\s*false/.test(body)) return { ok: false, partial: true, error: "partial_error" };
		return null;
	}

	// ---------------------------------------------------------------- 状态提示
	// 状态提示只显示在一个地方（聊天输入框上方），而且尽量短：对局里视野宝贵。
	var status = {
		label: null,
		hideAt: 0,

		el: function () {
			if (isValid(this.label)) return this.label;
			var root = null;
			try { root = $.GetContextPanel(); } catch (e) { return null; }
			var found = null;
			try { found = root.FindChildTraverse("DLChatStatus"); } catch (e) {}
			if (found) this.label = found;
			return found;
		},

		show: function (text, seconds) {
			var el = this.el();
			if (!el) return;
			writeText(el, text);
			try { el.visible = true; } catch (e) {}
			this.hideAt = nowSeconds() + (seconds || STATUS_HOLD_SECONDS);
		},

		tick: function () {
			if (!this.hideAt || nowSeconds() < this.hideAt) return;
			this.hideAt = 0;
			var el = this.el();
			if (el) { try { el.visible = false; } catch (e) {} }
		}
	};

	// ---------------------------------------------------------------- 失败留痕
	var lastFailure = { text: "", at: 0 };
	// 同一批聊天行会一起失败（桥不通时屏幕上几条同时超时），状态行和面板各刷一遍太吵。
	// 同一个原因在 NOTE_DEDUP_SECONDS 内只报一次；换了原因或者过了窗口照常报。
	var NOTE_DEDUP_SECONDS = 6;
	var lastNote = { text: "", at: 0 };

	function failureReason(res, fallback) {
		if (res && res.error) return String(res.error);
		// 回包被通道截断时 parseLoose 只能给 {ok:true, partial:true}：
		// 没有 error 字段，以前一律落到"未知原因"——玩家拿着这句话没法排查。
		if (res && res.partial) return "回包被截断（内容太长），已按不完整处理";
		if (!res) return "桥没响应（超时）";
		return fallback || "未知原因";
	}

	function noteFailure(direction, res, source) {
		var why = failureReason(res);
		lastFailure = { text: direction + " 失败：" + why, at: nowSeconds() };
		var key = direction + "|" + why;
		var now = nowSeconds();
		if (key === lastNote.text && now - lastNote.at < NOTE_DEDUP_SECONDS) {
			// 同一个原因刚报过：日志照记（排查要看全量），状态行/面板不再重复刷
			log("failed_dup:" + direction + ":" + String(source || "").substring(0, 60),
				{ error: why });
			return;
		}
		lastNote = { text: key, at: now };
		// 状态行给人话，但**不再砍成 24 个字符**：桥返回的中文说明里
		// "去哪配 Key"这种关键信息正好在尾巴上（短错误码仍然缩写）。
		status.show(shortError(why), 8);
		log("failed:" + direction + ":" + String(source || "").substring(0, 60),
			{ error: why });
	}

	function clearFailure() {
		if (!lastFailure.text) return;
		lastFailure = { text: "", at: 0 };
		lastNote = { text: "", at: 0 };     // 失败已经过去：同一个原因下次要能重新报出来
	}

	// ---------------------------------------------------------------- 自己发出去的消息
	// 我们把手打的中文换成英文再发出去，这条英文消息会像别人的消息一样回流到聊天区。
	//
	// 判据分两层，**第一层才是主判据**：
	//   ①（主）引擎给的标记：行里有 `SenderLocalClient` 面板，或行自带 `IsSelf` 类。
	//      原版布局的 snippet `ChatMessageSender_LocalClient` 就是这个，引擎渲染
	//      本地玩家的消息时会把这块塞进行里。**不依赖我们记得什么，格式怎么变都不失效。**
	//   ②（兜底）我们自己刚发出去的内容。要记**两种形式**：翻译前的原文 + 写进输入框的
	//      最终文本 —— 因为游戏渲染出来的未必和输入框里那串一模一样（前缀/截断/换行），
	//      只比对最终文本的话，一比就漏，表现就是"自己发的英文被翻回来了"。
	var sent = [];

	function rememberSent(original, finalText) {
		var now = nowSeconds();
		var forms = [];
		if (original) forms.push(String(original));
		if (finalText) forms.push(String(finalText));
		if (!forms.length) return;
		sent.push({ forms: forms, t: now });
		if (sent.length > 20) sent.shift();
	}

	function isOwnMessageByText(text) {
		var t = nowSeconds();
		var want = String(text || "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
		if (!want) return false;
		for (var i = sent.length - 1; i >= 0; i--) {
			if (t - sent[i].t > SENT_MEMORY_SECONDS) continue;
			for (var j = 0; j < sent[i].forms.length; j++) {
				if (sent[i].forms[j] === want) return true;
			}
		}
		return false;
	}

	// 引擎标记：这一行是不是"我发的"
	function isOwnRow(row) {
		if (!isValid(row)) return false;
		if (hasClass(row, "IsSelf")) return true;
		// class 而不是 id：原版 snippet 写的是 <Panel class="SenderLocalClient" />
		if (findByClass(row, "SenderLocalClient")) return true;
		var byId = null;
		try { byId = row.FindChildTraverse("SenderLocalClient"); } catch (e) {}
		return isValid(byId);
	}

	// 游戏自带的快捷语 / Ping：**游戏自己已经本地化过了**（原版 snippet
	// `ChatMessageContents_Ping` → `PingLabel`），我们再翻一遍就会出现
	// 「敌人消失！」被当成外文再翻一次的怪现象。
	function isQuickChatRow(row, contents) {
		if (isValid(contents)) {
			if (hasClass(contents, "Ping")) return true;
			var ping = null;
			try { ping = contents.FindChildTraverse("PingLabel"); } catch (e) {}
			if (isValid(ping)) return true;
		}
		if (!isValid(row)) return false;
		if (hasClass(row, "Ping")) return true;
		// Build 25614556 的气泡共用 ChatMessage 模板，普通文字也有图标/冷却节点。
		// 必须按引擎消息类型判断，不能看到 TargetHeroImage 就把所有聊天当作 Ping。
		var bubble = findByClass(row, "ChatBubble");
		var quickTypes = ["MessageType_AbilityPing", "MessageType_MapPing",
			"MessageType_PingWheel", "MessageType_ItemDraftReaction"];
		for (var i = 0; i < quickTypes.length; i++) {
			if (hasClass(row, quickTypes[i]) || hasClass(bubble, quickTypes[i])) return true;
		}
		var any = null;
		try { any = row.FindChildTraverse("PingLabel"); } catch (e) {}
		return isValid(any);
	}

	// ---------------------------------------------------------------- 读一行聊天
	// 游戏里有**三个**能出现聊天的地方，结构各不相同。挨个判断，绝不用"猜第一个有字的
	// 标签"这种兜底 —— 那个兜底会拿到发送者名字，等于把玩家名当消息翻。
	//
	//   ① 左下角聊天窗（按回车打开的）：ChatMessages > ChatMessage(类)
	//        正文在 MessageContents 子树里收集；发送者在 MessageSource 里
	//   ② 对局头顶气泡：Team1Chat/Team2Chat > Messages > ChatMessage(类) + ChatBubble(类)
	//        正文在气泡里的 MessageText（这个 id 只在气泡里存在）
	//   ③ 大厅/展开聊天：ChatLinesPanel > ChatLineContainer(类)
	//        正文在 ChatLine(类) 那一支
	//
	// 返回 null = 这一行不用管（读不到字、或是不该翻的）。
	function readMessageRow(row, surface) {
		if (!isValid(row)) return null;
		var contents = null;
		var text = "";
		var sender = "";
		var textLabel = null;

		if (surface === "lobby" || hasClass(row, "ChatLineContainer")) {
			// ③ 大厅行
			var line = findByClass(row, "ChatLine");
			text = collectText(line) || collectText(row);
			var persona = findByClass(row, "ChatPersona");
			sender = readText(persona);
			surface = "lobby";
		} else if (surface === "bubble" || hasClass(row, "ChatBubble")
			|| findByClass(row, "ChatBubble")) {
			// ② 头顶气泡行：没有 MessageSource，发送者拿不到。
			//
			// 官方布局（build_mod\vanilla\panorama\layout\citadel_hud_top_bar_chat.xml）：
			//   ChatMessage > #MessageContents > .ChatBubble > .TextContainer > .MessageWrapper > Label#MessageText
			// 官方样式（citadel_hud_top_bar_chat.vcss_c）里明确写着：
			//   .ChatMessage #MessageContents { flow-children: down; }
			//   .ChatMessage .ChatBubble .TextContainer { min-height: 24px; max-width: 240px; ... }
			// 所以译文挂在 **#MessageContents** 上最稳：它是纵向流，译文天然排在气泡正下方，
			// 而且不会挤进 .TextContainer 里跟 .bubble_bg（width/height:100%）抢位置。
			var bubble = findByClass(row, "ChatBubble") || row;
			try { textLabel = bubble.FindChildTraverse("MessageText"); } catch (e) {}
			// 输入中动画没有正文节点；不得退回整棵子树收字，否则会翻译冷却/状态文字。
			if (!isValid(textLabel) || hasClass(row, "MessageType_PlayerTyping")) return null;
			var box = null;
			try { box = row.FindChildTraverse("MessageContents"); } catch (e) {}
			contents = box || bubble;
			text = readText(textLabel);
			surface = "bubble";
		} else {
			// ① 聊天窗行
			var source = null;
			try { source = row.FindChildTraverse("MessageSource"); } catch (e) {}
			try { contents = row.FindChildTraverse("MessageContents"); } catch (e) {}
			// 正文：从 MessageContents 整棵子树收集（正文 Label 没有 id，不能按 id 找）
			text = collectText(contents);
			if (!text) text = collectText(row);
			var senderLabel = findByClass(source, "SenderName")
				|| findByClass(row, "SenderName");
			sender = readText(senderLabel);
			surface = "chat";
		}

		text = String(text || "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
		if (!text) return null;
		return {
			text: text,
			sender: sender || "",
			surface: surface,
			contents: contents,
			textLabel: isLabel(textLabel) ? textLabel : null,
			own: isOwnRow(row),
			quick: isQuickChatRow(row, contents)
		};
	}

	// 一行要不要翻：所有"不翻"的理由集中在这里，方便一眼复核。
	// 顺序有意为之：**先判身份（谁发的/是不是游戏快捷语），再判长度** ——
	// 否则一条很短的自有消息会被记成"too_short"，看着像"长度拦住的"，
	// 实际是身份判断没跑到（排查时会带偏）。
	function shouldSkipRow(info) {
		if (!info || !info.text) return "empty";
		if (info.quick) return "quick_chat";           // 游戏已本地化，翻了就是重复翻
		if (info.own) return "own_message";            // 我发的，别翻回来
		if (isOwnMessageByText(info.text)) return "own_text";
		if (info.text.charAt(0) === "/") return "command";
		if (info.text.replace(/\s/g, "").length < 2) return "too_short";
		// 对称多语接收：任何含可翻译文字的语种均支持，仅在明确已是目标语种时 0ms 跳过。
		if (!hasTranslatableChars(info.text)) return "not_translatable";
		if (alreadyTargetScript(info.text, receiveTargetLang())) return "already_target";
		if (channel.hints.receiveEnabled === false) return "receive_disabled";
		return "";
	}

	// ---------------------------------------------------------------- 聊天行翻译
	var rows = [];          // 见 handleRow 里的字段说明
	var origSeq = 0;        // 给"原文标签"起唯一 id
	// 每个界面各自记住"上次扫到第几行"（增量扫描）
	var scanState = { chat: { count: 0 }, bubble: { count: 0 }, lobby: { count: 0 } };
	// 末尾这几行每轮都重新看一眼：游戏会回收复用行面板，行数不变但内容换了
	// （只靠"上次扫到第几行"永远轮不到它们）。取 4 是因为屏幕上的聊天区也就同时显示
	// 几条，末 4 条足够覆盖"刚被复用、正要翻"的行，代价只是每轮多读几行文字。
	var RECHECK_TAIL = 4;

	function rowRecord(row) {
		for (var i = 0; i < rows.length; i++) if (rows[i].panel === row) return rows[i];
		return null;
	}

	// 只清理"属于这个容器、但已经从容器里消失"的行。
	//
	// ⚠ 必须按容器过滤：rows 是三个界面共用的。如果拿 A 界面的子面板去比对，
	// B 界面的行会被当成"已消失"清掉 —— 表现是"扫完气泡，聊天窗的记录全丢了"，
	// 于是每 250ms 重新翻一遍（离线测试台抓到过这个）。
	function pruneRows(live, surface) {
		var kept = [];
		for (var i = 0; i < rows.length; i++) {
			var r = rows[i];
			if (surface && r.surface !== surface) { kept.push(r); continue; }
			if (!isValid(r.panel)) continue;
			var stillThere = false;
			for (var j = 0; j < live.length; j++) if (live[j] === r.panel) { stillThere = true; break; }
			if (stillThere) kept.push(r);
		}
		rows = kept;
	}

	// 译文往哪儿贴：
	//   聊天窗（双语）—— **拼进正文那一格**（"英文 | 中文"），见 applyChatInlineTranslation
	//   气泡（双语）  —— 在"正文容器"下面另起一行（#MessageContents 是纵向流）
	//   替换模式      —— 直接把正文那段文字换掉，原文塞进一个默认收起、悬停才显示的标签
	function translationHost(rec) {
		var host = rec.contents;
		if (isValid(host)) return host;
		if (isValid(rec.panel)) return rec.panel;
		return null;
	}

	// ---------------------------------------------------------------- "翻译中"占位
	// 别人发来的消息要等 1 秒多才有译文（打字那一路只有 0.17 秒），中间那一段
	// 屏幕上什么都不发生。这里给这一行补一个**弱化的占位**，翻好之后原地换成译文，
	// 让"正在翻"和"翻完了"一眼分得出来。
	//
	// 三条铁律（都是踩过的坑换来的）：
	//   ① **绝不新建第二个标签**：替换模式的兜底靠 findTextLabel 的"子树里唯一一格
	//      有字的 Label"，多一个节点就会让它找不到目标。所以占位和译文**共用同一个面板**
	//      （rec.trans / 聊天窗那一格）。
	//   ② 占位和行内拼接都必须能被 readRowText 识破（见那里的 .DLChatPending 分支），
	//      否则占位文字会被当成消息原文再翻一遍。
	//   ③ 延迟显示：缓存命中是 0ms，慢了才显示 —— 否则每条消息都要闪一下。

	// 报文流：占位的显示/隐藏都不动 rec.chinese / rec.applied（那是"已翻好"的语义），
	// 两者之间的一致性全靠 rec.pending / rec.pendingShown 这一对。
	function hidePendingLabel(rec) {
		rec.pendingShownText = null;
		if (!rec || !rec.pendingShown) return;
		if (rec.inlinePending && isValid(rec.pendingLabel)) {
			// 聊天窗行内模式：占位是**写进游戏自己那格正文**的（"英文 | ···"），
			// 而且这一格同时供 readRowText 还原原文。退场时必须两步一起做：
			// 把格子还原、再摘掉 inline 记录。只删记录不还原的话，读行会读到
			// "英文 | ···"，被判成"这一行换内容了"再翻一遍（占位符被送去翻译）。
			//
			// ⚠ 还原成**纯原文**，不保留分隔符。踩过的坑：还原成 "英文 |" 时，
			// 万一接下来没有再显示占位（失败重试预算用完、或失败提示到点收掉），
			// 这一格就留着一个悬空的分隔符；下一轮扫描读到 "need urn |"，把它当成
			// **新的消息原文**又排进翻译（离线测试台的 queued 里抓到过 "need urn |"）。
			var before = readText(rec.pendingLabel);
			if (before === rec.original + (separatorText() || " | ") + PENDING_TEXT
				|| before === rec.original + (separatorText() || " | ") + "翻译失败") {
				writeText(rec.pendingLabel, rec.original);
			}
			inlineForget(rec.panel);
			setClass(rec.panel, "DLChatChatInline", false);
			rec.inlinePending = false;
		} else if (isValid(rec.pendingLabel)) {
			setClass(rec.pendingLabel, "DLChatPending", false);
			setClass(rec.pendingLabel, "DLChatFailed", false);
			try { rec.pendingLabel.visible = false; } catch (e) {}
		}
		rec.pendingShown = false;
	}

	// 占位和译文用的是同一个面板（见铁律 ①）：拿到还能用的那个，没有就新建一个。
	// sameHost 那个判断是给"聊天行被游戏回收复用"留的 —— 行换到别的容器时旧标签不能再写。
	function transLabelFor(rec, host) {
		if (isValid(rec.trans) && sameHost(rec.trans, host)) return rec.trans;
		try {
			rec.trans = $.CreatePanel("Label", host, "DLChatTrans" + (++origSeq));
			if (rec.trans) setClass(rec.trans, "DLChatTranslation", true);
		} catch (e) {}
		return rec.trans;
	}

	function setPendingVisual(rec, label, text, failed) {
		if (!isValid(label)) return;
		writeText(label, text);
		// 两个类**互斥**（.DLChatTranslation / .DLChatPending / .DLChatFailed）。
		// 为什么非要摘掉 .DLChatTranslation：它写着 `color: #ffffff`，而内联样式的
		// `color` 是个函数式颜色（ToPanelEventColor(...)），Panorama 解析不了这种
		// 语法时会**静默丢掉该属性** -> 占位就变成"白字 + 浅底"，在白气泡旁边看不见。
		// 反过来真译文到达时也要把这个类加回来（见 applyTranslation）。
		setClass(label, "DLChatTranslation", false);
		setClass(label, "DLChatPending", !failed);
		setClass(label, "DLChatFailed", !!failed);
		try { label.visible = true; } catch (e) {}
		rec.pendingLabel = label;
		rec.pendingShown = true;
		rec.pendingShownText = String(text);
		// 修复旧 Bug：此前传 !failed（failed=true 时变成 false），导致失败态被内联样式刷回正常配色。
		applyBubbleInlineStyle(label, failed ? "failed" : "pending");
	}

	// 聊天窗（行内双语）：临时写成 "英文 | ···"。
	// 有意**不建 rec.orig、不加 DLChatOriginalHidden** —— 原文这会儿就在眼前，
	// 而且那两个是"翻好之后"的状态，提前加上会让随后那次真翻译读到脏数据。
	// 但 **inlineRemember + 行上的 DLChatChatInline 必须现在就做**：这一格已经被我们
	// 改成了 "英文 | ···"，不记的话 readRowText 会把占位当成消息正文读出去
	// （离线测试台抓到过：clean=false -> 下一轮就会拿 "he is low ···" 去翻译）。
	function showChatInlinePending(rec) {
		var host = translationHost(rec);
		if (!isValid(host)) return false;
		var target = rec.textLabel;
		if (!isValid(target)) target = findChatTextCell(host);
		if (!isValid(target)) return false;
		if (rec.pendingShown && rec.pendingLabel === target) return true;   // 已经在显示
		hidePendingLabel(rec);                    // 先把旧的那份收掉，避免两份同时挂着
		var sep = separatorText() || " | ";
		var before = readText(target);            // 记下这格"原本的文字"（还原用）
		writeText(target, rec.original + sep + PENDING_TEXT);
		inlineRemember(target, {
			original: before || rec.original,
			finalText: rec.original + sep + PENDING_TEXT,
			cell: target
		});
		if (isValid(rec.panel)) {
			setClass(rec.panel, "DLChatChatInline", true);
			inlineRemember(rec.panel, {
				original: rec.original,
				finalText: rec.original + sep + PENDING_TEXT,
				cell: target,
				collected: rec.original
			});
		}
		rec.textLabel = target;
		rec.pendingLabel = target;
		rec.inlinePending = true;
		rec.pendingShown = true;
		rec.pendingShownText = PENDING_TEXT;
		return true;
	}

	function showPendingLabel(rec) {
		if (!isValid(rec.panel)) return;
		if (rec.surface === "chat") {
			if (showChatInlinePending(rec)) return;
			// 聊天窗找不到正文格：退回气泡那套（至少别丢反馈）
		}
		var host = translationHost(rec);
		if (!isValid(host)) return;
		try { host.style.flowChildren = "down"; } catch (e) {}
		setPendingVisual(rec, transLabelFor(rec, host), PENDING_TEXT, false);
	}

	// 失败提示：借用同一个标签（不新建节点），翻好了会原地被译文覆盖。
	function markRowFailed(rec, why) {
		if (!rec) return;
		rec.failedMarked = true;
		rec.failedAt = nowSeconds();
		rec.pending = false;
		rec.applied = false;
		if (!isValid(rec.panel)) return;
		var host = translationHost(rec);
		if (!isValid(host)) return;
		var label = rec.trans;
		if (isValid(label) && hasClass(label, "DLChatPending")) {
			setPendingVisual(rec, label, "翻译失败", true);   // 占位原地变失败提示
		} else if (rec.inlinePending && isValid(rec.pendingLabel)) {
			// 行内模式：正文格就是"译文"，把 "英文 | ···" 换成 "英文 | 翻译失败"。
			// 那格同时供 readRowText 还原原文，所以 inline 记录要跟着改成新内容
			// （inlineEntryFor 是"文字一模一样才算数"，不改就自动作废 -> 会被读成原文）。
			var sep = separatorText() || " | ";
			var finalText = rec.original + sep + "翻译失败";
			writeText(rec.pendingLabel, finalText);
			inlineRemember(rec.pendingLabel, {
				original: rec.original, finalText: finalText, cell: rec.pendingLabel
			});
			if (isValid(rec.panel)) {
				inlineRemember(rec.panel, {
					original: rec.original, finalText: finalText,
					cell: rec.pendingLabel, collected: rec.original
				});
			}
			rec.pendingShown = true;
			rec.pendingShownText = "翻译失败";
		} else {
			setPendingVisual(rec, transLabelFor(rec, host), "翻译失败", true);
		}
		log("row_failed:" + String(rec.original || "").substring(0, 40),
			{ why: String(why || "").substring(0, 80) });
	}

	function hasPendingFor(text) {
		var list = pendingByText[text];
		return !!(list && list.length);
	}

	// 这 0.25 秒一轮的扫描里，pending 的行会被 handleRow 直接跳过（"正在等译文，别重复发"），
	// 所以延迟显示、卡死判定、失败重排队都放在这里推进。复用已有的 0.5 秒 tick，
	// 不新增定时器（Panorama 的 Schedule 不是免费的）。
	function pendingTick(now) {
		var settled = [];
		var work = 0;
		for (var i = 0; i < rows.length && work < PENDING_SWEEP_MAX; i++) {
			var rec = rows[i];
			if (!isValid(rec.panel)) continue;

			// ① 行被游戏回收拿去显示别的消息了吗？
			// 这一步**每轮都要做**，不能因为"占位已经显示了"就跳过 ——
			// 聊天行是复用面板，不查的话旧占位会一直挂在新消息下面。
			// rowTextNow 会被 readRowText 还原：行内拼接和失败提示都不算"换了内容"。
			if (rowTextNow(rec.panel, rec.surface) !== rec.original) {
				hidePendingLabel(rec);
				continue;                              // 剩下的交给 handleRow 当新行处理
			}

			// ② 失败提示停留期：到点收掉。收掉后如果还欠着翻译（failed），
			//    下面的重排队会接手，占位会再出现一次 —— 观感上像"一直没翻出来"。
			if (rec.pendingShownText && rec.failedMarked
				&& now - (rec.failedAt || 0) > FAIL_SHOW_SECONDS) {
				hidePendingLabel(rec);
				rec.failedMarked = false;
			}

			if (rec.pending) {
				if (rec.pendingShown) continue;        // 已经显示着，别每轮重写
				work += 1;
				if (now - (rec.pendingSince || 0) >= PENDING_SHOW_DELAY) {
					showPendingLabel(rec);
					continue;
				}
				if ((rec.retry || 0) >= MAX_ROW_RETRY && now >= (rec.settleBy || 0)) {
					markRowFailed(rec, "timeout");     // 请求卡死且重试预算用完
				}
				continue;
			}

			if (rec.failedMarked) continue;
			if (rec.failed && !hasPendingFor(rec.original)) {
				settled.push(rec);                     // 排到循环后面再动：别边遍历边改状态
			}
		}
		// 失败后重排队（有界：rec.retry 记着已经失败过几次，超预算就只留失败提示）
		for (var k = 0; k < settled.length; k++) {
			var one = settled[k];
			one.failed = false;
			one.chinese = "";
			one.applied = false;
			translateRowText(one, one.original);
		}
	}

	function applyTranslation(rec, chinese) {
		var host = translationHost(rec);
		if (!isValid(host)) return;
		// 让宿主容器"向下排"。译文是追加的子元素，容器不纵向排的话它会被排到
		// 右边、或者叠在原文上。官方样式里气泡的 #MessageContents 和聊天窗的
		// MessageBody 本来就都是 down，这里只是保证万一不是也排得对。
		try { host.style.flowChildren = "down"; } catch (e) {}
		var bilingual = displayMode() === "bilingual";

		if (bilingual) {
			// 聊天窗走"行内拼接"（正文 + 分隔符 + 译文，和输入框/发出去的消息同一个写法），
			// 它有自己的挂载逻辑和一条硬约束，见 applyChatInlineTranslation。
			if (rec.surface === "chat") {
				// 正文格里那份 "英文 | ···" 先退场（hidePendingLabel 会把它还原成
				// "英文 | " 并摘掉 inline 记录），下面整体改写成 "英文 | 中文"
				hidePendingLabel(rec);
				if (applyChatInlineTranslation(rec, host, chinese)) return;
				// 找不到可改写的正文 Label 时往下走，退回"独立标签"那条老路（至少不丢内容）
			}
			// 气泡（头顶）与兜底：译文标签挂在正文容器下面
			// （容器已改成纵向流，所以译文稳定出现在正文下方）
			// 占位和译文**共用一个标签**（见 transLabelFor 的说明）：占位已经建过就原地改写，
			// 少一个节点，也顺带避开 findTextLabel 的"唯一一格有字"约束。
			var label = transLabelFor(rec, host);
			if (isValid(label)) {
				// 占位那份类/可见性要先摘掉，并把 .DLChatTranslation 加回来：
				// 这里不清的话，翻好了还带着 pending 的浅色样式；而在真机上两个类同时
				// 挂着时，.DLChatTranslation 的 `color: #ffffff` 会让内联那层解析失败被丢掉。
				setClass(label, "DLChatTranslation", true);
				setClass(label, "DLChatPending", false);
				setClass(label, "DLChatFailed", false);
				try { label.visible = true; } catch (e) {}
				rec.pendingShown = false;
				rec.pendingShownText = null;
				writeText(label, chinese);
				// 气泡行额外写一遍内联样式：官方 HUD 顶栏那套样式的作用域不一定覆盖到
				// 我们注入的标签（BabelTower 就在这里踩过：套了类也取不到底色，
				// 退化成"透明底浅色字"看不见）。内联样式优先级最高，绕开作用域问题。
				if (rec.surface === "bubble") applyBubbleInlineStyle(label);
			}
			if (isValid(rec.panel)) setClass(rec.panel, "DLChatBilingual", true);
			rec.chinese = chinese;
			rec.applied = true;
			if (!rec.logged) { rec.logged = true; logRowStructure(rec.surface, host, rec); }
			return;
		}
		hidePendingLabel(rec);                     // 替换模式要改写正文，占位（挂在容器上的）先收掉

		// 替换模式：把正文那段文字改写掉
		var target = rec.textLabel;
		if (!isValid(target)) target = findTextLabel(host);
		if (!isValid(target)) return;                   // 找不到可改写的节点就不动（宁可不动，也别乱写）
		if (!isValid(rec.orig)) {
			try {
				rec.orig = $.CreatePanel("Label", host, "DLChatOrig" + (++origSeq));
				if (rec.orig) setClass(rec.orig, "DLChatOriginal", true);
			} catch (e) {}
		}
		if (isValid(rec.orig)) writeText(rec.orig, rec.original);
		writeText(target, chinese);
		setClass(target, "DLChatTranslatedText", true);
		// 刚从"双语行内"切过来的行：正文里还留着 "英文 | 中文"，要还原成纯英文再改写，
		// 否则悬停看到的是中英混排。
		clearChatInline(rec);
		rec.textLabel = target;
		rec.chinese = chinese;
		rec.applied = true;
		if (isValid(rec.panel)) setClass(rec.panel, "DLChatTranslated", true);
		if (!rec.logged) { rec.logged = true; logRowStructure(rec.surface, host, rec); }
	}

	// 正文那一格到底是哪个面板。
	//
	// ⚠ 不能像 findTextLabel 那样"找子树里唯一有字的 Label"就完事：第二次给同一行写译文时，
	// 那一格已经有字了，而 findTextLabel 从宿主（#MessageContents）往下走，会越过正文格、
	// 直接把**宿主自己**（甚至更外层的行容器）当成目标 —— 结果是把 "英文 | 中文" 写进
	// #ChatMessages，整行文字被反复拼接（离线测试台抓到过这个）。
	// 官方结构是 #MessageContents > Panel.Text > Label，所以按这个形状精确取；取不到再退回旧办法。
	function findChatTextCell(host) {
		// 游戏原版 snippet（chat.vxml_c，见 build_mod/vanilla/panorama/layout/chat.xml:15）是：
		//     <snippet name="ChatMessageContents_Text"><Panel class="Text"><Label text="{s:message_text}" /></Panel></snippet>
		// **Text 是 class，不是 id** —— 一开始按 id 找（childById）在真机上永远匹配不到，
		// 于是一路退到"子树里唯一有字的 Label"那条老路，多一个标签就找不着（离线测试台抓到过）。
		var text = findByClass(host, "Text");
		if (isValid(text)) {
			var kids = childrenOf(text);
			for (var i = 0; i < kids.length; i++) {
				if (isLabel(kids[i])) return kids[i];
			}
		}
		var byId = childById(host, "Text");            // 有的版本可能给了 id，顺手兜一层
		if (isValid(byId)) {
			var kids2 = childrenOf(byId);
			for (var j = 0; j < kids2.length; j++) {
				if (isLabel(kids2[j])) return kids2[j];
			}
		}
		for (var d = 0; d < 4 && isValid(host); d++) {
			var lbl = findTextLabel(host);
			if (isValid(lbl)) return lbl;
			try { host = host.GetParent(); } catch (e) { break; }
		}
		return null;
	}

	// 聊天窗双语：把中文**拼进正文那一格**，而不是另起一个标签挂在下面。
	//
	// 为什么要改成这样（这是本次修复的核心）：
	//   ① 独立标签只能排在气泡**下面**。而聊天区是写死的 height: 200px + overflow: squish scroll，
	//      最新一条又恰好贴在容器边界上，输入框那一行（#ChatControls，background-color: #000e，
	//      只是 opacity: 0 并不收起）又是**后画的兄弟节点** —— 于是最新一条的"下方"同时被
	//      裁切和遮挡，译文建出来了却看不见（mod.log 里那条 kids=2 就是证据）。
	//   ② 拼进正文那一格，文字就在游戏自己的白气泡内部：气泡本来就会跟着文字长高、换行，
	//      没有"多出来的那块空间"可以被裁；而且和输入框里 "中文 | 英文" 的写法完全一致。
	//
	// 代价（已知并接受）：消息会高一截，聊天区能同时显示的行数变少。
	function applyChatInlineTranslation(rec, host, chinese) {
		var target = rec.textLabel;
		if (!isValid(target)) target = findChatTextCell(host);
		if (!isValid(target)) return false;             // 找不到就交给调用方走兜底
		var sep = separatorText() || " | ";

		if (!isValid(rec.orig)) {
			try {
				rec.orig = $.CreatePanel("Label", host, "DLChatOrig" + (++origSeq));
				if (rec.orig) setClass(rec.orig, "DLChatOriginal", true);
			} catch (e) {}
		}
		if (isValid(rec.orig)) {
			writeText(rec.orig, rec.original);
			// 双语行内模式下原文就在眼前，悬停那份不显示（CSS 按这个类收掉）；
			// 换成"替换原文"时会把类摘掉，它自己回来。
			setClass(rec.orig, "DLChatOriginalHidden", true);
		}
		// 写之前先把这一格"原本的文字"记下来：行内拼接后它就不是原文了，
		// 而下一轮扫描读到的必须是原文（否则中文会被当成下一条消息的原话）。
		var before = readText(target);
		var finalText = rec.original + sep + chinese;
		writeText(target, finalText);
		setClass(target, "DLChatTranslatedText", true);
		inlineRemember(target, {
			original: before || rec.original,
			finalText: finalText,
			cell: target
		});
		if (isValid(rec.panel)) {
			setClass(rec.panel, "DLChatChatInline", true);
			setClass(rec.panel, "DLChatBilingual", false);   // 不再用"独立标签"那套样式
			// 行容器也记一份"整行正文"：这样别处从 MessageContents 那一层收集文字时，
			// 拿到的是干净的英文原文，而不是再拼一遍 "英文 | 中文"。
			inlineRemember(rec.panel, {
				original: rec.original,
				finalText: finalText,
				cell: target,
				collected: rec.original
			});
		}
		rec.textLabel = target;
		rec.trans = target;      // "译文落在哪儿"的答案：就是正文那一格（自检/日志读它）
		rec.chinese = chinese;
		rec.applied = true;
		keepChatPinned(rec.panel);
		if (!rec.logged) { rec.logged = true; logRowStructure(rec.surface, host, rec); }
		return true;
	}

	// 把一行从"双语行内"状态里退出来：摘掉类、丢掉记录。
	// ⚠ **不要**把正文写回 rec.original：这行此刻往往已经被游戏填进了新消息，
	// 写回去就是把新消息吃掉（离线测试台抓过这个 bug）。正文的还原只在"替换原文"
	// 那条路上做，而那条路会自己写目标格。
	function clearChatInline(rec) {
		if (!rec || !hasClass(rec.panel, "DLChatChatInline")) return;
		setClass(rec.panel, "DLChatChatInline", false);
		inlineForget(rec.panel);
		if (isValid(rec.textLabel)) inlineForget(rec.textLabel);
		if (isValid(rec.orig)) {
			setClass(rec.orig, "DLChatOriginalHidden", false);
			// 这一行已经被游戏填进新消息了：挂在行上的"悬停原文"必须跟着换成新原文，
			// 否则它留着的还是上一条，切到"替换原文"或悬停时看到的就是旧消息。
			writeText(rec.orig, rec.original || "");
		}
	}

	// 把聊天区重新钉回"最新那一端"。
	// 引擎不会因为新增内容而自动滚动（CS2 自己的 chat.js 也是每次追加后显式调一次）；
	// 而 #ChatMessages 是 scaleY(-1) 翻转过的，所以 ScrollToBottom() 在翻转空间里
	// 对应的是**视觉上的顶端 = 最新消息那一端**，正是我们要的。
	function keepChatPinned(row) {
		if (hasClass(row, "ChatMessage")) return;       // 有行上下文时只处理聊天行
		var root = null;
		try { root = $.GetContextPanel(); } catch (e) { return; }
		var box = view("ChatMessages", root);
		if (!isValid(box) || box === root) return;
		call0(box, "ScrollToBottom");
	}

	// 我们创建的那个译文标签是不是还挂在同一个宿主下（聊天行会回收复用）
	function sameHost(label, host) {
		try { return label.GetParent() === host; } catch (e) { return true; }
	}

	// 气泡译文的内联样式兜底（三态：normal / pending / failed，支持 3 套 Deadlock 主题与字号）。
	// 为什么非要有这一手：官方 HUD 顶栏那套样式（citadel_hud_top_bar_chat.vcss_c）
	// 用的是 `.ChatMessage .ChatBubble .TextContainer #MessageText` 这种**长选择器**，
	// 我们注入的标签不在那条链上，套自己类名又可能受作用域影响 -> 结果就是
	// "标签建出来了、也有文字，但是透明底 + 浅色字，等于看不见"。
	// 内联样式优先级最高，与作用域无关，同时跟随设置页的 bubble_theme / bubble_font_size 实时变化。
	function applyBubbleInlineStyle(label, pendingOrState) {
		if (!isValid(label)) return;
		var s = null;
		try { s = label.style; } catch (e) { return; }
		if (!s) return;
		var mode = (pendingOrState === "failed" || pendingOrState === "pending"
			|| pendingOrState === "normal")
			? pendingOrState
			: (pendingOrState ? "pending" : "normal");
		var cfg = activeBubbleStyle();
		var theme = BUBBLE_THEMES[cfg.theme] || BUBBLE_THEMES.noir;
		var pal = theme[mode] || theme.normal;
		var px = (mode === "normal") ? cfg.size : Math.max(12, cfg.size - 1);
		try {
			s.fontFamily = BUBBLE_FONT_FAMILY;
			s.backgroundColor = pal.bg;
			s.color = pal.color;
			s.fontSize = px + "px";
			s.fontStyle = "normal";
			s.fontWeight = "normal";
			s.letterSpacing = "0.2px";
			s.border = pal.border;
			s.borderLeft = pal.borderLeft;
			s.borderRadius = pal.radius;
			s.padding = "4px 10px";
			s.marginTop = "4px";
			s.marginLeft = "20px";
			s.maxWidth = "230px";
			s.whiteSpace = "normal";
			s.width = "fit-children";
			s.height = "fit-children";
			s.textShadow = pal.shadow;
		} catch (e) {}
	}

	// 玩家在面板里切换气泡主题或字号时，立刻重绘当前仍可见的头顶气泡译文。
	function restyleVisibleBubbles() {
		for (var i = 0; i < rows.length; i++) {
			var r = rows[i];
			if (!r || r.surface !== "bubble" || !isValid(r.trans)) continue;
			var mode = hasClass(r.trans, "DLChatFailed") ? "failed"
				: (hasClass(r.trans, "DLChatPending") ? "pending" : "normal");
			applyBubbleInlineStyle(r.trans, mode);
		}
	}

	// 在正文容器里找"该被改写的那段文字"：只有一格非空 Label 时才敢用。
	// 多于一格就分不清哪格是正文（比如气泡里还带发送者），宁可不动。
	function findTextLabel(host) {
		var found = [];
		(function walk(p, depth) {
			if (!isValid(p) || depth > 6) return;
			if (isLabel(p) && readText(p).replace(/\s/g, "").length) found.push(p);
			var kids = childrenOf(p);
			for (var i = 0; i < kids.length; i++) walk(kids[i], depth + 1);
		})(host, 0);
		return found.length === 1 ? found[0] : null;
	}

	// 处理一行。rec 的字段：
	//   panel    游戏给的行面板（回收复用的单位）
	//   contents 正文容器（译文往这下面贴）
	//   original 原文（用来判断"这个面板是不是换了内容"）
	//   applied  已经翻好了  pending 正在翻  retry 欠几次重试
	function handleRow(row, surface) {
		var info = readMessageRow(row, surface);
		var rec = rowRecord(row);

		if (rec) {
			if (rec.pending) return;                     // 正在等译文，别重复发
			if (!info) { rec.applied = false; return; }   // 这一行暂时读不到字
			if (rec.applied && !rec.retry
				&& info.text === rec.original) return;    // 翻过了、内容没变
			if (info.text !== rec.original || info.own) {
				// 面板被回收拿去显示别的消息了（聊天行会复用）：当新行重来
				clearChatInline(rec);                    // 上一轮的 "英文 | 中文" / 悬停原文要清掉
				hidePendingLabel(rec);                   // 上一轮的"翻译中/翻译失败"占位也要收掉
				rec.original = info.text;
				rec.contents = info.contents;
				rec.textLabel = info.textLabel || null;
				rec.own = info.own;
				rec.quick = info.quick;
				rec.surface = surface;
				rec.applied = false;
				rec.chinese = "";
				rec.retry = 0;
				rec.fails = 0;                       // 换了一条新消息：重试预算重新算
				rec.logged = false;
			}
		} else {
			rec = {
				panel: row, contents: info.contents, textLabel: info.textLabel || null,
				original: info.text, own: info.own, quick: info.quick,
				surface: surface,
				chinese: "", orig: null, trans: null, logged: false,
				applied: false, pending: false, retry: 0,
				// "翻译中"占位那一套（见 pendingTick）
				pendingLabel: null, pendingShown: false, pendingShownText: null,
				pendingSince: 0, settleBy: 0, queuedAt: 0, inlinePending: false,
				failed: false, fails: 0, failedMarked: false, failedAt: 0
			};
			rows.push(rec);
		}

		var why = shouldSkipRow(info);
		if (why) {
			// 记成"已处理"，免得每 250ms 重新判断同一行
			rec.applied = true;
			rec.chinese = info.text;
			rec.skipped = why;
			return;
		}
		rec.skipped = "";
		rec.retry = 0;
		translateRowText(rec, info.text);
	}

	// ---- 同一句话只翻一次 ----------------------------------------------------
	// 为什么需要：同一句 "b b b" 在聊天区出现两行就发两次请求。桥那边有缓存，
	// 但**队列是串行的**，第二次照样占一个槽位（本机 100~200ms，云端 300~600ms），
	// 排队时就是白等。这里在客户端记一份"翻过的"，命中直接用。
	var CACHE_MAX = 64;
	var SAME_LANG_SENTINEL = "\u0000SAME";
	var cacheMap = {};       // target\0text -> 译文或 SAME_LANG_SENTINEL
	var cacheOrder = [];     // 最近使用的 key（末尾最新），满了淘汰最老的

	function cacheKey(text) {
		return receiveTargetLang() + "\u0000" + text;
	}

	function cacheClear() {
		cacheMap = {};
		cacheOrder = [];
	}

	function cacheGet(text) {
		var key = cacheKey(text);
		var hit = cacheMap[key];
		if (typeof hit !== "string") return null;
		var at = cacheOrder.indexOf(key);
		if (at !== -1) { cacheOrder.splice(at, 1); cacheOrder.push(key); }
		return hit;
	}

	function cachePut(text, chinese) {
		if (!text || !chinese) return;
		var key = cacheKey(text);
		if (typeof cacheMap[key] !== "string") cacheOrder.push(key);
		cacheMap[key] = chinese;
		while (cacheOrder.length > CACHE_MAX) {
			var old = cacheOrder.shift();
			delete cacheMap[old];
		}
	}

	function cacheForget(text) {
		var key = cacheKey(text);
		delete cacheMap[key];
		var at = cacheOrder.indexOf(key);
		if (at !== -1) cacheOrder.splice(at, 1);
	}

	// 同一个句子正在翻的时候，后面来的相同句子挂到同一批等待者上（single-flight）：
	// 既不多发请求，也不会漏掉任何一行的显示。
	var pendingByText = {};

	function translateRowText(rec, text) {
		var now = nowSeconds();
		rec.pending = true;
		rec.retry = 0;
		rec.failed = false;
		// ⚠ rec.retry 是"这一批等待者收到过几次空回包"，每开一批都会归零 —— 它**不能**
		// 当重试上限用（那样就等于无限重试）。累计失败次数单独记在 rec.fails 上，
		// 只有这一行真的换了内容才清零（见 handleRow 的"面板被回收"分支）。
		rec.pendingSince = now;            // 大于 PENDING_SHOW_DELAY 才显示"翻译中"
		rec.settleBy = now + REQUEST_TIMEOUT + PENDING_SETTLE_BUMP;
		rec.queuedAt = now;
		var cached = cacheGet(text);
		if (cached !== null) {
			rec.pending = false;
			hidePendingLabel(rec);         // 命中缓存是 0ms：占位绝不该出现（免得闪一下）
			rec.fails = 0;
			if (cached === SAME_LANG_SENTINEL) {
				rec.applied = true;
				rec.chinese = text;
				rec.skipped = "already_target_language";
			} else {
				applyTranslation(rec, cached);
			}
			return;
		}
		var waiters = pendingByText[text];
		if (waiters) { waiters.push(rec); return; }   // 同一句正在翻：挂上去，不再发请求

		waiters = pendingByText[text] = [rec];
		rec.queuedNow = true;      // 给离线测试台数"这一轮真的发了几条请求"
		// 对称多语接收：sourceLanguage="auto"，targetLanguage="incoming" 由桥按当前 receive_target_lang 路由
		// compact=true：图片通道剥离周期心跳已同步的 _ui_hints，单句回包从 ~314B 降至 ~84B
		bus.send("translate", {
			text: text, sourceLanguage: "auto", targetLanguage: "incoming", compact: true
		}, REQUEST_TIMEOUT, function (res) {
			var list = pendingByText[text] || [];
			delete pendingByText[text];                // 所有权转移给这一批（重排队会另开一批）
			var out = (res && res.ok && res.translation) ? res.translation : "";
			settleRowText(text, out, list, res);
		});
	}

	// 一批等待者的收尾：翻好了贴译文，没翻出来按"有界重试"处理。
	// 超时由 bus 在请求真正发出后处理，回调到这里时只收尾仍在等待的行。
	// ⚠ 别在这里 delete pendingByText[text]：同一句话可能在收尾之后马上开了**新的一批**
	// （失败重排队），按 text 删会把新批次从表里摘掉，后面的同句消息就挂不上去了。
	// 列表的所有权归调用方：回调捕获 list 时就把它从表里摘下来。
	function settleRowText(text, out, list, res) {
		if (!list) return;
		var isSame = !!(res && res.ok && (
			res.skipped === "already_target_language" || (out && normEq(out, text))
		));
		var settled = false;
		for (var i = 0; i < list.length; i++) {
			var one = list[i];
			if (!one.pending) continue;                // 已经被别的路径收掉了，别重复处理
			one.pending = false;
			settled = true;
			if (isSame) {
				hidePendingLabel(one);
				one.fails = 0;
				one.applied = true;
				one.chinese = text;
				one.skipped = "already_target_language";
			} else if (out) {
				one.fails = 0;
				applyTranslation(one, out);
			} else if (isValid(one.panel)) {
				one.applied = false;
				one.retry = (one.retry || 0) + 1;
				one.fails = (one.fails || 0) + 1;
				// 失败提示挂在这一行上（原来这种"翻不出来"完全没有反馈），到点收掉；
				// 超过重试预算就只留提示、不再自动重发（靠不置 rec.failed 实现，见 pendingTick）
				markRowFailed(one, res ? res.error : "no_response");
				one.failed = (one.fails <= MAX_ROW_RETRY);
			}
		}
		if (!settled) return;                         // 迟到的兜底/回包不能制造一次失败
		if (isSame) {
			cachePut(text, SAME_LANG_SENTINEL);
			clearFailure();
			for (var s = 0; s < list.length; s++) markRowDirty(list[s]);
		} else if (out) {
			cachePut(text, out);
			clearFailure();
			log("in:" + text + " => " + out, { viaCache: !!(res && res.viaCache) });
			// 桥按通道预算截断过这条译文：在状态行说明一次，让玩家知道
			// 屏幕上的译文是"到这儿为止"，而不是模型少翻了半句
			if (res && res.truncated) {
				status.show("这条消息太长，译文已截断显示（原文 " + text.length
					+ " 字符）", 6);
			}
			// 同一个游戏面板可能已经换了内容，新内容按"新行"再走一遍
			for (var k = 0; k < list.length; k++) markRowDirty(list[k]);
		} else {
			noteFailure("接收→" + (TARGET_LANG_SHORT[receiveTargetLang()] || "译"), res, text);
		}
	}

	// 面板被游戏回收复用后，行上的文字换了：清掉记录，下次扫描当新行处理
	function markRowDirty(rec) {
		if (!isValid(rec.panel) || !rec.applied) return;
		var info = readMessageRow(rec.panel, rec.surface);
		if (!info) return;
		if (info.text === rec.original) return;   // 还是同一句，正常
		rec.applied = false;
		rec.chinese = "";
		rec.original = info.text;
	}

	// ---------------------------------------------------------------- 扫描
	// 三个界面各扫各的，**互不短路**（一个界面有活动不能把另外两个跳过：
	// 头顶气泡和聊天窗经常同时有消息）。每个容器记住"上次扫到第几行"，
	// 只处理新增的 —— 省 CPU，也天然是"按到来顺序翻"。
	//
	// ⚠ 但"只处理新增的"不够：**游戏会回收复用聊天行**（同一块面板换一句新话）。
	// 那种情况下行数不变、位置也不变，只靠 state.count 永远轮不到它 —— 表现就是
	// "某一行之后，聊天窗再也不出中文了"（离线测试台用回收场景抓到过）。
	// 所以末尾 RECHECK_TAIL 行每轮都重新看一眼：内容还是原样就什么都不做（handleRow 里有
	// "翻过了、内容没变"的短路），真被换掉了才当成新行重译。
	//
	// surface: "chat"（聊天窗）/ "bubble"（头顶气泡）/ "lobby"（大厅展开聊天）
	function scanSurface(container, surface) {
		if (!isValid(container)) return;
		var live = childrenOf(container);
		pruneRows(live, surface);
		var state = scanState[surface];
		if (!state) state = scanState[surface] = { count: 0 };
		// 列表变短 = 聊天被清空/重建，从头再来
		if (live.length < state.count) state.count = 0;
		var from = state.count;
		// 首次（或刚重建）时只处理最后几条：历史消息没必要一次翻一大堆
		if (from === 0 && live.length > BOOTSTRAP_TAIL) from = live.length - BOOTSTRAP_TAIL;
		// 同一轮扫描到的多条新消息先一起入队，结束时统一 pump 以便合并成一次批量并发请求。
		bus.deferPumpDepth += 1;
		try {
			// 从旧到新处理，译文出现顺序和聊天一致
			for (var i = from; i < live.length; i++) handleRow(live[i], surface);
			state.count = live.length;
			// 末尾几条可能"发送者/正文"是晚一拍才填上的，多扫一遍兜住
			var tailFrom = Math.max(0, live.length - 2);
			for (var j = tailFrom; j < live.length; j++) handleRow(live[j], surface);
			// 见 changedRows 的说明：已被处理过、但可能被游戏就地改写的行，也要重新看一眼
			recheckChangedRows(live, surface);
		} finally {
			bus.deferPumpDepth -= 1;
			if (bus.deferPumpDepth <= 0) {
				bus.deferPumpDepth = 0;
				bus.pump();
			}
		}
	}

	// 一行正文的当前文字（读不出来返回 null = 这一行现在不用管）。
	// 用 recordFor 而不是 rowRecord：它是"行 -> 记录"的唯一入口，和 handleRow 看的是同一份数据。
	function rowTextNow(row, surface) {
		var info = null;
		try { info = readMessageRow(row, surface); } catch (e) { return null; }
		return (info && info.text) ? info.text : null;
	}

	// 已处理过的行里，挑出"正文和当时记的不一样"的重新交给 handleRow。
	//
	// 为什么必须有这一步：**游戏会回收复用聊天行**（同一块面板换一句新话），行数不变、
	// 位置也不变，只靠"上次扫到第几行"永远轮不到它。早期的做法只重扫末尾两行，结果
	// "倒数第二行被复用"就漏了（离线测试台用回收场景一步步抓出来的）。
	// 这里改成重扫"我们真的写过译文的、最近的那几行"：只有写过的行才可能被复用改写，
	// 数量恒定，代价与历史消息条数无关。
	function recheckChangedRows(live, surface) {
		var checked = 0;
		for (var i = rows.length - 1; i >= 0 && checked < RECHECK_TAIL; i--) {
			var rec = rows[i];
			if (!rec || !rec.applied || rec.pending) continue;
			if (surface && rec.surface !== surface) continue;
			var here = false;
			for (var k = 0; k < live.length; k++) if (live[k] === rec.panel) { here = true; break; }
			if (!here) continue;
			checked += 1;
			var now = rowTextNow(rec.panel, surface);
			if (!now || now === rec.original) continue;   // 还是同一句，正常
			handleRow(rec.panel, surface);
		}
	}

	// 容器引用缓存 + 按上下文职责分区扫描：避免空闲时每秒几十次对整棵 HUD 树做 FindChildTraverse 深搜。
	var surfaceCache = {
		allowChat: true, allowBubble: true, allowLobby: true,
		chat: null, chatAt: -10,
		bubble: null, bubbleAt: -10,
		lobby: null, lobbyAt: -10,
		input: null, inputAt: -10
	};

	function cachedSurface(key, finder, root) {
		var hit = surfaceCache[key];
		if (isValid(hit)) return hit;
		var now = nowSeconds();
		if (now - surfaceCache[key + "At"] < 3.0) return null;
		surfaceCache[key + "At"] = now;
		hit = finder(root);
		surfaceCache[key] = hit || null;
		return hit;
	}

	function scanAllSurfaces() {
		var root = null;
		try { root = $.GetContextPanel(); } catch (e) { return; }
		if (!isValid(root)) return;
		if (surfaceCache.allowChat) {
			scanSurface(cachedSurface("chat", function (r) { return view("ChatMessages", r); }, root), "chat");
		}
		if (surfaceCache.allowBubble) {
			scanSurface(cachedSurface("bubble", bubbleContainer, root), "bubble");
		}
		if (surfaceCache.allowLobby) {
			scanSurface(cachedSurface("lobby", function (r) { return view("ChatLinesPanel", r); }, root), "lobby");
		}
	}

	// 按 id 找容器（找不到返回 null，交给下一层兜底）
	function view(id, root) {
		var found = null;
		try { found = root.FindChildTraverse(id); } catch (e) {}
		return isValid(found) ? found : null;
	}

	// 头顶气泡的容器。
	//
	// 官方布局（build_mod\vanilla\panorama\layout\citadel_hud_top_bar_chat.xml，反解自 pak01）是：
	//     CitadelHudTopBarChat > Panel#Messages
	// **没有 Team1Chat / Team2Chat** —— 那两个 id 只在别的（旧版/他人）布局里存在。
	// 我们一开始照那个层级找，两个都不在 -> 返回 null -> 气泡行一条都没扫过
	// （开机日志里头顶条那个界面报 `surfaces=none`，就是这个原因）。
	// 所以顺序反过来：先看"Messages 是不是就在手边"，再退回旧层级兜底。
	function bubbleContainer(root) {
		if (!isValid(root)) return null;

		// ① 本地图：root 自己就是 Messages，或它的直接子级里有 Messages
		var self = null;
		try { self = root.id || ""; } catch (e) {}
		if (self === "Messages") return root;
		var direct = directChildById(root, "Messages");
		if (direct) return direct;

		// ② 旧层级：Team1Chat / Team2Chat > Messages （别的游戏版本可能长这样）
		var ids = ["Team1Chat", "Team2Chat"];
		for (var i = 0; i < ids.length; i++) {
			var chat = view(ids[i], root);
			var box = chat ? view("Messages", chat) : null;
			if (box) return box;
		}

		// ③ 再兜一层：按官方类名找实例，再看它下面有没有 Messages
		var chats = [];
		try {
			if (typeof root.FindChildrenWithClassTraverse === "function") {
				chats = root.FindChildrenWithClassTraverse("CitadelHudTopBarChat") || [];
			}
		} catch (e) {}
		for (var j = 0; j < chats.length; j++) {
			if (chats[j] === root) continue;
			var box2 = view("Messages", chats[j]);
			if (box2) return box2;
		}

		// ④ 最后：整棵树里第一个叫 Messages 的面板（FindChildTraverse 是深度查找）
		return view("Messages", root);
	}

	// 只在直接子级里按 id 找一个面板（不递归）。
	// 为什么需要它：气泡容器 Messages 是**根面板的直接子级**，
	// 直接找比全树深搜更准，也不会误抓到别处的同名面板。
	function directChildById(parent, id) {
		var kids = childrenOf(parent);
		for (var i = 0; i < kids.length; i++) {
			var k = kids[i];
			var kid = "";
			try { kid = k.id || ""; } catch (e) {}
			if (kid === id) return k;
		}
		return null;
	}

	// ---------------------------------------------------------------- 输入框：任意语言 -> 配置目标语言
	var inputBusy = false;
	var lastSendOutput = "";
	var chatInputVisible = false;
	var lastAttentionAt = 0;
	// 发送路径的失败记忆：{sig, n, until}
	//   sig   = 正文 + 错误码（换一句话就重新计数）
	//   n     = 连续失败次数
	//   until = 冷却到这个时刻（秒，用 tickCount 的秒数）
	var sendFail = { sig: "", n: 0, until: 0 };

	// 玩家打开聊天框时，若桥在线但缺 API Key 或上次翻译报错，主动补提示一次，
	// 解决开游戏加载期间 8 秒状态提示早已过期、玩家只看到状态灯却不知道怎么修的问题。
	function remindIfNotReady(inp, force) {
		var vis = panelOnScreen(inp);
		var justOpened = vis && !chatInputVisible;
		chatInputVisible = vis;
		if (!vis || (!justOpened && !force)) return vis;
		if (!bus.bridgeUp) return vis;
		var now = nowSeconds();
		if (!force && lastAttentionAt && now - lastAttentionAt < 15) return vis;
		if (bus.keySet === false) {
			lastAttentionAt = now;
			status.show("通译 缺 API Key（打开 " + settingsUrl() + " 配置）", 10);
		} else if (bus.backendError) {
			lastAttentionAt = now;
			status.show("通译 异常：" + shortError(bus.backendError), 8);
		}
		return vis;
	}

	function sendBlocked() {
		return nowSeconds() < (sendFail.until || 0);
	}

	// 拔掉输入框末尾的触发串，让它不再命中触发条件。
	// 这是"停止自激"的关键一步：光复位 inputBusy 不够 —— 0.1 秒后扫描器会
	// 再一次看到那两个尾随空格，于是又发一次请求（实测就是这个死循环）。
	// 不走 $.Msg：那个通道在游戏里看不到（要靠推日志），而这条路径本来就是
	// "出问题了才走到"，状态行会同时给出人话提示。
	function clearTriggerSpaces(inp, trigger) {
		try {
			var text = readText(inp);
			if (text.length < trigger.length) return false;
			if (text.substring(text.length - trigger.length) !== trigger) return false;
			writeText(inp, text.substring(0, text.length - trigger.length));
			log("send_retry_stop:" + text.length);
			return true;
		} catch (e) { return false; }
	}

	// 触发键：默认两下空格；设置里可切成三下。兼容中文输入法误开全角时的全角空格。
	function triggerString() {
		return channel.hints.trigger === "double_space" ? "  " : TRIGGER;
	}

	function matchTriggerSuffix(text) {
		var half = triggerString();
		if (text.length >= half.length && text.substring(text.length - half.length) === half) {
			return half;
		}
		var full = half.length === 2 ? "\u3000\u3000" : "\u3000\u3000\u3000";
		if (text.length >= full.length && text.substring(text.length - full.length) === full) {
			return full;
		}
		return "";
	}

	// 把要说的话规整成**一行**：
	//   · 换行 -> 空格。游戏聊天框里按 Shift+Enter 会真的换行，带着换行去翻译，
	//     译文里就有换行，发出去变成两条消息（也顺带破坏"自己发的消息"识别）。
	//   · 连续空白 -> 一个空格。两个空格是触发键，不能留在正文里。
	//   · 首尾空白去掉。
	function sanitizeBody(text) {
		return String(text == null ? "" : text).replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
	}

	// 聊天框快捷命令（不会发给队友）：
	//   · /ty off / /tongyi off / /通译 关          -> 一键暂停收发翻译（免唤鼠标）
	//   · /ty on  / /tongyi on  / /通译 开          -> 一键恢复收发翻译
	//   · /tongyi / /通译 / /设置 / /dlchat / /cfg -> 提示在浏览器打开设置页
	function checkSettingsCommand(inp) {
		var raw = readText(inp).replace(/^\s+|\s+$/g, "");
		var lower = raw.toLowerCase();
		if (lower === "/ty off" || lower === "/tongyi off" || raw === "/通译 关") {
			writeText(inp, "");
			setAllEnabled(false);
			return true;
		}
		if (lower === "/ty on" || lower === "/tongyi on" || raw === "/通译 开") {
			writeText(inp, "");
			setAllEnabled(true);
			return true;
		}
		if (lower === "/tongyi" || lower === "/dlchat" || lower === "/cfg"
			|| raw === "/通译" || raw === "/设置") {
			writeText(inp, "");
			status.show("请在浏览器打开 " + settingsUrl() + " 调整设置", 6);
			return true;
		}
		return false;
	}

	function scanInput() {
		var root = null;
		try { root = $.GetContextPanel(); } catch (e) { return; }
		var inp = cachedSurface("input", function (r) { return view("ChatInput", r); }, root);
		if (!isValid(inp)) return;
		// 聊天输入框未打开时直接短路，不在后台空读文本或跑正则。
		if (!remindIfNotReady(inp, false)) return;
		if (inputBusy) return;
		if (checkSettingsCommand(inp)) return;
		if (channel.hints.sendEnabled === false) return;      // 设置里关掉了中->英
		// 上一句刚失败过：冷却期内不重发（否则会每 0.1 秒打一个请求，
		// 把单槽通道占满、屏幕上别人的聊天行全排在后面）
		if (sendBlocked()) return;

		var text = readText(inp);
		var trigger = matchTriggerSuffix(text);
		if (!trigger) return;

		var body = sanitizeBody(text.substring(0, text.length - trigger.length));
		if (!body || !hasTranslatableChars(body)) return;    // 过滤空串与纯数字/纯符号
		// 放宽单字非拉丁输入（如“撤  ”“上  ”“来  ”“中  ”），仅拦截单个 ASCII 字母防误触
		if (body.length < 2 && ASCII_LETTER_RE.test(body)) return;
		if (channel.hints.glossary && KEEP_SEND_RE.test(body)) return;
		if (lastSendOutput && body === lastSendOutput) {
			// 刚转写完的内容再次误按触发空格：直接拔掉空格，防止二次套娃翻译
			clearTriggerSpaces(inp, trigger);
			return;
		}

		var targetCode = sendTargetLang();
		if (alreadyTargetScript(body, targetCode)) {
			// 字面上已明确是发送目标语种：0ms 拔掉触发空格并提示
			clearTriggerSpaces(inp, trigger);
			status.show("已是" + (TARGET_LANG_LABEL[targetCode] || "目标语言") + "，无需翻译", 4);
			return;
		}

		inputBusy = true;
		status.show("翻译中…", 30);
		var expected = text;                          // 翻译期间用户可能继续打字，回来要对比
		// lane="fast"：玩家自己触发的，插到队首 —— 不排在屏幕上那堆聊天行后面
		// sourceLanguage="auto" + targetLanguage="outgoing"：任意语言输入 -> 用户配置的 send_target_lang
		bus.send("translate", {
			text: body, sourceLanguage: "auto", targetLanguage: "outgoing", compact: true
		}, REQUEST_TIMEOUT, function (res) {
			inputBusy = false;
			var resStl = res && (res.stl || res.sendTargetLang);
			var effCode = (resStl && TARGET_LANG_LABEL[resStl])
				? resStl : targetCode;
			var langLabel = TARGET_LANG_LABEL[effCode] || "目标语言";
			var langShort = TARGET_LANG_SHORT[effCode] || "译";
			if (!(res && res.ok && res.translation)) {
				// 失败要**有界**：同一句连续失败到上限就拔掉触发空格并明确告知，
				// 不能让它每 0.1 秒自己重发一次（那是个死循环，还会饿死接收路径）
				var sig = body + "|" + ((res && res.error) || "no_response");
				if (sendFail.sig !== sig) sendFail = { sig: sig, n: 0, until: 0 };
				sendFail.n += 1;
				sendFail.until = nowSeconds()
					+ (SEND_BACKOFF[Math.min(sendFail.n, SEND_BACKOFF.length - 1)] || 5);
				noteFailure("发送→" + langShort, res, body);
				// ⚠️ 必须传 res.error 而不是 res：shortError 里第一句是 String(err)，
				// 传整个响应对象会显示成 "[object Object]"（实测在游戏里就是这样，
				// 玩家看到一句"翻译失败（[object Object]）"，等于没有原因）。
				// fallback 用 failureReason()，它能把"回包被截断 / 桥没响应"也说清楚。
				var why = shortError((res && res.error) || failureReason(res));
				status.show("翻译失败：" + why, 8);
				if (sendFail.n >= SEND_MAX_FAILS) {
					clearTriggerSpaces(inp, trigger);
					status.show("翻译失败，已停止自动重试（" + why
						+ "）；处理后可重新按空格触发", 10);
				}
				return;
			}
			sendFail = { sig: "", n: 0, until: 0 };       // 成功就清空失败记忆
			if (readText(inp) !== expected) {
				// 输入框内容在等结果的时候变了：不能覆盖玩家正在打的字
				status.show("输入已改变，未替换（译文：" + res.translation + "）", 8);
				log("out_stale:" + body + " => " + res.translation);
				return;
			}
			if (res.skipped === "already_target_language" || normEq(res.translation, body)) {
				writeText(inp, body);
				try { if (typeof inp.SetFocus === "function") inp.SetFocus(); } catch (e) {}
				clearFailure();
				status.show("已是" + langLabel + "，无需翻译", 4);
				return;
			}
			// 发出去的内容按设置决定：只发译文，还是双语都留
			var finalText = res.translation;
			if (channel.hints.outgoingMode === "bilingual") {
				finalText = body + separatorText() + res.translation;
			}
			lastSendOutput = finalText;
			// 两种形式都记：原文（游戏可能原样显示原文）+ 最终文本（也可能照搬）
			rememberSent(body, finalText);
			writeText(inp, finalText);
			try { if (typeof inp.SetFocus === "function") inp.SetFocus(); } catch (e) {}
			clearFailure();
			status.show((channel.hints.outgoingMode === "bilingual"
				? ("已转成" + langLabel + "（双语对照），回车发送")
				: ("已转成" + langLabel + "，回车发送")),
				STATUS_HOLD_SECONDS);
			log("out:" + body + " => " + finalText);
		}, "fast");
	}

	function watchInput() {
		var root = null;
		try { root = $.GetContextPanel(); } catch (e) { return false; }
		var inp = null;
		try { inp = root.FindChildTraverse("ChatInput"); } catch (e) {}
		if (!isValid(inp)) return false;
		// 有事件钩子就挂一个（键入立刻响应）；轮询照旧保留做兜底
		try {
			if (typeof inp.SetPanelEvent === "function") {
				inp.SetPanelEvent("ontextentrychange", function () { scanInput(); });
			}
		} catch (e) {}
		return true;
	}

	// ---------------------------------------------------------------- 启动
	// 状态提示只显示在一个地方（聊天输入框上方），而且尽量短：对局里视野宝贵。
	// 失败时把**具体原因**塞进提示里，这样看一眼截图就能定位是哪一段断了。
	//
	// 注意最后那一条：只有"传输层的机器码"才缩写，**桥返回的中文说明原样保留**。
	// 以前一律砍成 24 个字符，"API Key 无效或未设置（在 http://localhost:8791/settings
	// 里填）"正好在尾巴上被砍掉 —— 最该看到的那句没了。
	function shortError(err) {
		// 传进来的是**错误字符串**（res.error / 机器码），但历史上有过把整个响应
		// 对象传进来的写法，String({}) 会得到 "[object Object]" —— 玩家看到的就是
		// "翻译失败（[object Object]）"，等于没有任何原因。这里主动兜住：
		// 对象就取它的 .error / .message，取不到就说"未知错误"。
		if (err && typeof err === "object") {
			err = err.error || err.message || err.reason || "";
			if (!err) return "未知错误（桥没给原因）";
		}
		var e = String(err || "unknown");
		if (e.indexOf("[object ") === 0) return "未知错误（桥没给原因）";
		if (e.indexOf("timeout_no_page") === 0) return "面板未加载";
		if (e.indexOf("timeout_no_response") === 0) return "面板无响应";
		if (e.indexOf("timeout") === 0 || e === "http_timeout") return "超时";
		if (e.indexOf("no_bridge_panel") === 0) return "无桥面板";
		if (e.indexOf("seturl_failed") === 0) return "SetURL 失败";
		if (e.indexOf("http_failed") === 0) return "直连失败";
		if (e.indexOf("http_threw") === 0 || e.indexOf("http_no_promise") === 0) return "直连不可用";
		if (e === "image_timeout") return "图片通信超时";
		if (e === "image_load_failed" || e === "image_request_failed") return "图片请求失败";
		if (/^image_bad_/.test(e)) return "图片回包校验失败";
		if (e === "image_unavailable" || e === "image_owner_changed") return "图片通道不可用";
		if (e === "ipc_response_too_large") return "回包过长";
		// 桥侧的机器码也要说人话：这些以前会原样透出（玩家看不懂 payload_too_long）
		if (e.indexOf("payload_too_long") === 0) return "内容太长，通道装不下（换短句重试）";
		if (e.indexOf("bridge_timeout") === 0) return "桥处理超时";
		if (e.indexOf("internal_error") === 0) return "桥内部错误：" + e.substring(0, 60);
		if (e.indexOf("empty_text") === 0) return "空文本，没什么可翻的";
		if (e.indexOf("bad_json") === 0) return "请求格式不对（桥版本可能不匹配）";
		// 已经像人话（含中文或空格）：原样给出去，别再砍
		if (/[\u4e00-\u9fff]/.test(e) || e.indexOf(" ") !== -1) {
			return e.length > 80 ? e.substring(0, 80) + "…" : e;
		}
		return e.substring(0, 24);
	}

	function showHealthResult(res) {
		if (res && res.ok) {
			if (res.keySet === false) {
				status.show("通译 缺 API Key（打开 " + settingsUrl() + " 配置）", 10);
			} else if (bus.backendError) {
				status.show("通译 异常：" + shortError(bus.backendError), 8);
			} else {
				status.show(channel.mode === "image" ? "通译 就绪" : (channel.mode === "http"
					? "通译 就绪（直连）" : "通译 就绪（面板）"), 4);
			}
		} else if (bus.bridgeUp) {
			// 单次探测失败不能推翻同一界面的成功翻译。
			status.show("通译 可用 · 状态检测稍后重试", 5);
		} else if (bus.consecutiveFailures < 2) {
			status.show("通译 正在确认连接…", 5);
		} else {
			// 两个布局各有独立通道；只报告当前界面，不能断言整个桥已停。
			status.show("通译 当前界面暂未连通，正在重试", 8);
			log("health_unavailable:" + shortError(res && res.error)
				+ (channel.panelDead ? " panelDead" : "") + " [" + diag() + "]");
		}
	}

	function healthTick() {
		bus.send("health", { view: "compact", mod: MOD_VERSION }, REQUEST_TIMEOUT, showHealthResult);
	}

	function boot() {
		// 整个启动流程包一层：出错就把原因写到状态行上。
		// 之前脚本一旦在启动时抛异常，游戏里看到的是"状态灯灰色 + 状态行停在初始值"，
		// 从外面完全看不出发生了什么 —— 现在至少能一眼看到崩在哪。
		try {
			bootInner();
		} catch (e) {
			try { status.show("通译 脚本错误：" + e, 60); } catch (e2) {}
			try { $.Msg("[dlchat] boot failed: " + e + "\n"); } catch (e3) {}
		}
	}

	function bootInner() {
		var root = null;
		try { root = $.GetContextPanel(); } catch (e) { return; }
		var hasTopBar = false, hasChatList = false, hasInput = false;
		try { hasTopBar = isValid(root.FindChildTraverse("Messages")); } catch (e) {}
		try { hasChatList = isValid(root.FindChildTraverse("ChatMessages")); } catch (e) {}
		try { hasInput = isValid(root.FindChildTraverse("ChatInput")); } catch (e) {}

		var scope = hasTopBar ? "topbar" : (hasInput ? "chat" : "unknown");
		// 按上下文职责分工：气泡实例只扫 Messages，聊天窗只扫 ChatMessages/ChatLinesPanel；
		// 离线测试台把三者挂在同一根面板下时全部放行。
		surfaceCache.allowChat = !hasTopBar || hasChatList || hasInput;
		surfaceCache.allowBubble = hasTopBar || (!hasChatList && !hasInput);
		surfaceCache.allowLobby = !hasTopBar || hasChatList || hasInput;
		var panelFound = isValid(bus.findPanel());
		var canHttp = probeHttpChannel();

		// 主通道：HTML 面板事件。必须在任何导航之前注册，否则第一批事件会漏掉。
		if (channel.mode === "panel") registerPanelEvents();
		noHotkey();
		exportSelfTest();
		updateDot();

		// 头顶气泡那块不显示状态：对局里一直挂着一行字太吵，而且同一个提示
		// 会在两个布局里各显示一份。翻译本身照常工作。
		var quiet = hasTopBar && !hasInput;

		// 三个聊天容器各找到了没有 —— 这是"收不到消息"时第一个要看的数字。
		// 聊天窗 = ChatMessages，气泡 = 根面板下的 Messages，大厅 = ChatLinesPanel
		function surfacesFound() {
			var root = null;
			try { root = $.GetContextPanel(); } catch (e) { return "?"; }
			if (!isValid(root)) return "?";
			var bits = [];
			if (view("ChatMessages", root)) bits.push("chat");
			if (bubbleContainer(root)) bits.push("bubble");
			if (view("ChatLinesPanel", root)) bits.push("lobby");
			return bits.length ? bits.join("+") : "none";
		}

		log("boot", {
			scope: scope, mod: MOD_TAG, topBar: hasTopBar, chatList: hasChatList,
			input: hasInput, bridgePanel: panelFound, channel: channel.mode,
			probe: channel.probeError, events: channel.eventsRegistered,
			eventErrors: channel.eventErrors, hotkey: channel.hotkey,
			surfaces: surfacesFound()
		});

		if (!quiet) {
			if (!panelFound && !canHttp && channel.mode !== "image") {
				status.show("通译：没有可用通道（布局未生效？）", 15);
				return;
			}
			status.show(channel.mode === "image" ? "通译 正在连接…"
				: "通译 通道：" + (canHttp ? "直连" : "面板"), 6);
		}

		var probeUrl = BRIDGE_BASE + "/api/v1/health";
		function startRequests() {
			if (channel.mode === "image") { healthTick(); return; }
			if (channel.mode === "panel" && !quiet) {
				status.show("通译 等面板显示…", 12);
			}
			// 面板通道必须等面板真的渲染出来（聊天面板打开）再动它
			var waitDeadline = nowSeconds() + 90;
			waitForPanel(waitDeadline, function (onScreen) {
				channel.panelOnScreen = onScreen;
				if (channel.mode === "panel" && !onScreen && !quiet) {
					status.show("通译：面板未显示（打开聊天框再试）", 8);
				}
				var afterApi = function () {
					if (channel.mode === "panel") {
						probePanelNavigation(function () {
							if (!quiet && channel.mode === "panel") {
								status.show("通译 探针 G:" + (channel.pingLocal ? 1 : 0)
									+ "/" + (channel.pingIp ? 1 : 0), 6);
							}
							healthTick();
						});
						return;
					}
					healthTick();
				};
				if (channel.mode === "panel" && channel.probeError === "no_promise_no_sendrequest") {
					probeApiShapes(probeUrl, function () {
						if (apiProbe.cbShape) {
							channel.mode = "http";
							channel.httpStyle = "cb";
							log("api callback shape found: " + apiProbe.cbShape, apiProbe);
						}
						afterApi();
					});
					return;
				}
				afterApi();
			});
		}
		// 三个布局（聊天窗 + 两队头顶气泡）彻底错峰探测与心跳：
		//   · 首次探测：chat=2.0s / Team1Chat=3.5s / Team2Chat=5.0s
		//   · 周期增量心跳：chat 每 45s，两队头顶气泡每 120s 且错开 +20s/+40s，永不同秒撞车
		var startDelay = 2.0;
		var periodicInterval = HEALTH_INTERVAL;
		var firstPeriodicDelay = HEALTH_INTERVAL;
		if (quiet) {
			startDelay = 3.5;
			periodicInterval = QUIET_HEALTH_INTERVAL;
			firstPeriodicDelay = 65;
			var anc = root;
			for (var ad = 0; ad < 8 && isValid(anc); ad++) {
				var aid = "";
				try { aid = String(anc.id || ""); } catch (e) {}
				if (aid === "Team2Chat") { startDelay = 5.0; firstPeriodicDelay = 85; break; }
				if (aid === "Team1Chat") { startDelay = 3.5; firstPeriodicDelay = 65; break; }
				anc = call0(anc, "GetParent");
			}
		}
		try { $.Schedule(startDelay, startRequests); } catch (e) { startRequests(); }
		function periodicHealth() {
			if (bus.bridgeUp) {
				// 已在线时只在通道完全空闲时发一次极简增量心跳（带 rev），配置没变只回 ~54B。
				if (!bus.inflight && !bus.queue.length) {
					var hPayload = { view: "compact", mod: MOD_VERSION };
					if (bus.settingsRev > 0) hPayload.rev = bus.settingsRev;
					bus.send("health", hPayload, REQUEST_TIMEOUT, function (res) {
						if (!quiet && res && res.ok && res.keySet === false) {
							status.show("通译 缺 API Key（打开 " + settingsUrl() + " 配置）", 8);
						}
					}, "bg");
				}
				try { $.Schedule(periodicInterval, periodicHealth); } catch (e) {}
				return;
			}
			// 断线时按 25s 间隔尝试重连，不拖到 120s。
			if (channel.mode === "panel" && channel.panelDead) {
				channel.mode = null;
				channel.panelDead = false;
				probeHttpChannel();
			}
			healthTick();
			try { $.Schedule(RECONNECT_INTERVAL, periodicHealth); } catch (e) {}
		}
		try { $.Schedule(firstPeriodicDelay, periodicHealth); } catch (e) {}

		// 三个界面一起扫（互不短路）：聊天窗 / 头顶气泡 / 大厅展开聊天。
		// 每 0.25 秒一次，但每个界面内部只处理"新增的行"，所以绝大多数 tick 是空转。
		every(ROW_SCAN_SECONDS, function () { scanAllSurfaces(); });
		if (hasInput) {
			watchInput();
			every(INPUT_SCAN_SECONDS, scanInput);
		}
		every(0.5, function () {
			status.tick();
			// "翻译中"占位要按时间推进：延迟 0.4 秒才显示、失败提示到点收掉、
			// 失败的行重排队。放在这里是为了复用已有的 tick，不新增定时器。
			pendingTick(nowSeconds());
		});
	}

	try { $.Schedule(0.3, boot); } catch (e) {}
})();
