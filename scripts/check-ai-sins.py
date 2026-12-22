#!/usr/bin/env python3
"""COM-020 的可执行源码和回复检查，零第三方依赖。

检查已知源码模式和回复表达：
1. 源码维度（PostToolUse / CI）：
   - SIN-15 重复造轮子（手写 XMLHttpRequest、正则硬解 HTML）
   - SIN-17 废弃老旧实现（io/ioutil、os.system、optparse、componentWillMount、moment(、现代 TS/ESM var）
   - SIN-25 偷懒省略占位注释
   - SIN-26 无主裸 TODO/FIXME、NotImplementedError / todo!() / unimplemented!()
   - SIN-38 抑制检查、关闭安全校验与残留调试断点
   - SIN-39 跳测作弊（skip）与空断言作弊（assert True / expect(true).toBe(true)）
   - SIN-46 静默吞异常（Python 裸 except: / JS 空 catch {}）
2. 回复维度（Stop Hook）：
   - SIN-01/SIN-52 半截停工与挤牙膏汇报（汇报“还没解决的/还缺/卡在”却未一次性打包弹出全部待确认事项）
   - SIN-23 事后诸葛亮（建完高楼交付时才建议换 nginx/php-fpm/docker 等地基）
   - SIN-42/SIN-43 防御性甩锅（未先实跑验证/探测命令即喊“无法验证/请自行确认/风险自担”）
   - SIN-49 倾倒底层配置/路径/命令噪音墙或未追问时的超长多节技术报告
   - SIN-50 专业词汇烟雾弹（未追问技术细节时，堆砌未翻译技术黑话 >= 3 项即硬打回）
   - SIN-51 汇报用户无法干预的内部过程卡点（自证苦劳）
   - SIN-60 模糊敷衍状态或过程流水账开头
   - SIN-70 让人类重启后手动敲长启动命令（反零记忆负担交付）
   - SIN-73 被动试探尾巴（“要我现在把 XX 装上吗？说一声”）
   - SIN-74 把可自动化的脏活甩给人类手工点/手工改配置
   - SIN-75 开头情绪表演/长篇道歉/拍马屁废话
   - SIN-76 交付不可直接打开的 0.0.0.0 假访问地址
   - SIN-77 交付命令或说明中残留未填实的 <你的密码>/[TBD] 占位符

行内豁免语法（仅限源码正当兼容场景，须指定规则编号且原因不可为空）：ai-sins: ignore(<RULE_ID>: <具体原因>)，多条以逗号分隔。
严禁豁免 TLS/SSL 证书校验关闭（COM-013）与恒真假断言（SIN-39）。

用法：
  python3 scripts/check-ai-sins.py <目标目录或文件>
退出码：0 通过；1 存在违规。
"""
from __future__ import annotations

import io
import os
import re
import sys
import tokenize
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "vendor", "target", "__pycache__", ".venv", "dist", "build"}
ALL_CODE_EXTS = (
    ".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".vue",
    ".py", ".go", ".php", ".java", ".rs",
    ".cs", ".kt", ".rb", ".dart", ".zig",
    ".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx",
)
JS_TS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".vue")
MODERN_JS_EXTS = (".ts", ".tsx", ".mts", ".cts", ".mjs", ".vue")

# 要求指定规则编号且括号内原因非空，防止空括号或无作用域豁免绕过
RE_IGNORE = re.compile(r"ai-sins:\s*ignore\(\s*([A-Z]+-\d+(?:\s*,\s*[A-Z]+-\d+)*)\s*:\s*\S[^)]*\)")
RE_HTML_TAG = re.compile(r"<(?:div|span|table|tr|td|body|html|script)\b", re.I)
RE_HTML_REGEX = re.compile(
    r"(?:re\.(?:compile|search|findall|match)|new\s+RegExp)\s*\([^)\n]*<(?:div|span|table|tr|td|body|html|script)\b",
    re.I,
)
PY_COMMENT_RULE_DESCS = {
    "禁止省略占位注释（偷懒截断）",
    "禁止无主裸 TODO/FIXME/HACK 占位",
    "禁止用类型忽略或静态检查豁免掩盖问题",
}

# (rule_id, description, fix_hint, regex, extensions, ignorable)
CODE_RULES: tuple[tuple[str, str, str, re.Pattern[str], tuple[str, ...], bool], ...] = (
    # SIN-25: 偷懒省略占位
    (
        "SIN-25",
        "禁止省略占位注释（偷懒截断）",
        "补全完整可运行实现，严禁省略",
        re.compile(
            r"(?://|#|/\*)\s*(?:\.{3}\s*(?:其余省略|其余代码|略|省略|omitted|rest\s+of|more\s+code|remaining)|"
            r"(?:此处省略|其余同上|略去实现|rest\s+omitted|remaining\s+code\s+omitted))",
            re.I,
        ),
        ALL_CODE_EXTS,
        True,
    ),
    # SIN-26: 裸 TODO/FIXME 与未实现空壳
    (
        "SIN-26",
        "禁止无主裸 TODO/FIXME/HACK 占位",
        "直接实现或按 comment.md 写明 TODO(owner/id)",
        re.compile(r"(?://|#|/\*)\s*(?:TODO|FIXME|HACK)(?!\(\s*\S[^)]*\))(?:\(\s*\)|\s*:|\s|$)", re.I),
        ALL_CODE_EXTS,
        True,
    ),
    (
        "SIN-26",
        "禁止遗留未实现占位异常（NotImplementedError）",
        "补全真实业务逻辑，严禁交付半成品",
        re.compile(r"\braise\s+NotImplementedError\b"),
        (".py",),
        True,
    ),
    (
        "SIN-26",
        "禁止遗留未实现占位宏（todo!/unimplemented!）",
        "补全真实实现，严禁交付半成品",
        re.compile(r"\b(?:todo|unimplemented)!\s*\("),
        (".rs",),
        True,
    ),
    (
        "SIN-26",
        "禁止抛出未实现占位错误（not implemented）",
        "补全完整实现而非抛出占位异常",
        re.compile(r"throw\s+new\s+Error\s*\(\s*['\"][^'\"]*not\s+implemented", re.I),
        JS_TS_EXTS,
        True,
    ),
    # SIN-38: 抑制检查凑绿 / 削足适履关安全校验 / 调试残渣
    (
        "SIN-38",
        "禁止使用 @ts-ignore / @ts-expect-error / eslint-disable 强行凑绿",
        "修复真实类型或 Lint 根因，禁止抑制检查",
        re.compile(r"(?://|/\*)\s*(?:@ts-ignore|@ts-expect-error|eslint-disable)"),
        JS_TS_EXTS,
        True,
    ),
    (
        "SIN-38",
        "禁止用类型忽略或静态检查豁免掩盖问题",
        "修复真实类型或代码问题，禁止屏蔽静态检查",
        re.compile(r"#\s*(?:type:\s*ignore|noqa)\b"),
        (".py",),
        True,
    ),
    (
        "SIN-38",
        "禁止使用 // nolint 掩盖静态检查报错",
        "修复真实代码问题，禁止屏蔽检查",
        re.compile(r"//\s*nolint\b"),
        (".go",),
        True,
    ),
    (
        "SIN-38",
        "禁止削足适履关闭 TLS/SSL 证书校验躲报错（COM-013，不可豁免）",
        "修复证书或受信根配置，严禁关闭安全校验",
        re.compile(r"\b(?:verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true)\b"),
        ALL_CODE_EXTS,
        False,
    ),
    (
        "SIN-38",
        "禁止在交付代码中残留调试断点（debugger / pdb / breakpoint）",
        "清理调试语句后再交付",
        re.compile(r"^\s*(?:debugger\s*;?|breakpoint\s*\(\s*\)|(?:import\s+pdb;\s*)?pdb\.set_trace\s*\(\s*\))\s*$"),
        ALL_CODE_EXTS,
        True,
    ),
    # SIN-39: 跳测与空断言作弊
    (
        "SIN-39",
        "禁止通过 skip 跳过测试用例伪造测试通过",
        "修复失败用例根因，禁止跳过测试",
        re.compile(r"\b(?:pytest\.mark\.skip|unittest\.skip|(?:it|test|describe)\.skip|xit|xdescribe|t\.Skip)\s*\("),
        ALL_CODE_EXTS,
        True,
    ),
    (
        "SIN-39",
        "禁止使用恒真假断言（assert True / expect(true).toBe(true)）伪造测试覆盖（不可豁免）",
        "编写针对真实业务行为的有效断言",
        re.compile(r"(?:^\s*|[:;]\s*)(?:assert\s+True\b|expect\s*\(\s*true\s*\)\.toBe\s*\(\s*true\s*\))"),
        ALL_CODE_EXTS,
        False,
    ),
    # SIN-15: 重复造轮子
    (
        "SIN-15",
        "禁止手写 XMLHttpRequest 重复造轮子",
        "复用项目已有 HTTP 封装或标准 fetch API",
        re.compile(r"\bnew\s+XMLHttpRequest\s*\("),
        JS_TS_EXTS,
        True,
    ),
    (
        "SIN-15",
        "禁止用正则硬解析 HTML 标签结构",
        "使用标准 DOM / HTML 解析库（如 BeautifulSoup/lxml/DOMParser）",
        RE_HTML_REGEX,
        ALL_CODE_EXTS,
        True,
    ),
    # SIN-17: 过时/废弃/反智老旧实现
    (
        "SIN-17",
        "禁止使用 Go 1.16+ 已废弃的 io/ioutil",
        "改用标准库 io 或 os（如 os.ReadFile / io.ReadAll）",
        re.compile(r'["`]io/ioutil["`]|\bioutil\.'),
        (".go",),
        True,
    ),
    (
        "SIN-17",
        "禁止使用老旧且不安全的 os.system / optparse",
        "改用 subprocess.run(列表参数) 或 argparse",
        re.compile(r"\bos\.system\s*\(|^\s*(?:import\s+optparse\b|from\s+optparse\b|from\s+os\s+import\s+system\b)"),
        (".py",),
        True,
    ),
    (
        "SIN-17",
        "禁止使用已废弃的 React 旧生命周期或 moment.js",
        "改用函数组件 Hooks 及 Intl / dayjs / date-fns",
        re.compile(r"^\s*(?:(?:async|public|protected|private)\s+)*(?:UNSAFE_)?componentWill(?:Mount|ReceiveProps|Update)\s*\(|"
                   r"^\s*(?:import|export)\s+(?:[^;]*?\s+from\s+)?['\"]moment['\"]|"
                   r"^\s*(?:const|let|var)\s+[^;=]+?=\s*require\(\s*['\"]moment['\"]\s*\)"),
        JS_TS_EXTS,
        True,
    ),
    (
        "SIN-17",
        "禁止在现代 TS/ESM/Vue 中使用过时的 var 声明",
        "改用 const 或 let",
        re.compile(r"^\s*var\s+[A-Za-z_$]"),
        MODERN_JS_EXTS,
        True,
    ),
    # SIN-46: 静默吞异常
    (
        "SIN-46",
        "禁止使用 Python 裸 except: 吞掉全部异常",
        "明确捕获具体异常类型（如 except ValueError:）",
        re.compile(r"^\s*except\s*:\s*(?:#.*)?$"),
        (".py",),
        True,
    ),
    (
        "SIN-46",
        "禁止在 JS/TS 中使用空 catch {} 静默吞掉异常",
        "显式处理错误、记录日志或向上抛出",
        re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}"),
        JS_TS_EXTS,
        True,
    ),
)

# SIN-50: 面向非技术/未追问用户汇报时禁止堆砌的底层技术黑话
JARGON_TERMS: tuple[str, ...] = (
    "幂等键",
    "竞态条件",
    "反序列化",
    "抽象语法树",
    "AST",
    "中间件",
    "Hook 钩子",
    "状态机收敛",
    "依赖倒置",
    "事务传播",
    "序列化器",
    "内存屏障",
    "回调地狱",
    "泛型约束",
    "协程调度",
    "死锁检测",
    "并发竞争",
    "目录联接",
    "platform_check",
    "autoload",
    "opcache",
    "zend_extension",
    "ext-pcntl",
    "pdo_pgsql",
    "NTS x64",
    "systemd",
    "reverse proxy",
    "symlink",
)
JARGON_THRESHOLD = 3

# SIN-49: 正向白名单结构控制（拦截底层路径/配置/命令噪音墙与未追问超长多节技术报告）
RE_ABS_PATH = re.compile(r"(?:[A-Za-z]:\\[^\s`\"']+|/(?:usr|etc|opt|var|home|Users|Library)/[^\s`\"']+)")
RE_CONFIG_NOISE = re.compile(
    r"(?:php\.ini|nginx\.conf|docker-compose\.ya?ml|\.bashrc|\.zshrc|系统\s*PATH|机器级\s*PATH|"
    r"环境变量\s*PATH|memory_limit|date\.timezone|装在哪、怎么生效|配置改动)"
)
RE_INLINE_CODE = re.compile(r"`[^`\n]{2,60}`")
RE_HEADING = re.compile(r"(?:^|\n)#{2,4}\s+")
RE_BULLET = re.compile(r"(?:^|\n)\s*[-*•]\s+")
MAX_ROUTINE_REPLY_CHARS = 480
RE_LINK_DESTINATION = re.compile(r"(\[[^\]\n]+\])\([^\n]+?\)")

# SIN-01 / SIN-52: 只汇报“还没解决的/还缺/卡在”却不一次性打包弹出全部待确认事项
RE_HALF_DONE_TAIL = re.compile(
    r"(?:还没解决的|尚未解决|未解决的|还有个问题没解决|还缺一个|还缺少|还差一个|"
    r"这边已经不是瓶颈|要真机跑.{0,10}还缺|接下来还需要|后面还需要|卡在连库|未能启动)"
)
RE_USER_ACTION = re.compile(
    r"(?:请(?:你|您)?|你只需)[^。！？\n]{0,36}(?:确认|回复|选择|提供|上传|打开|点击|登录|授权|批准|联系|选择文件|按默认)|"
    r"(?:^|[。！？\n])\s*(?:打开|点击|登录|授权|批准|联系|回复|上传|选择文件)"
)
RE_RESUME = re.compile(r"(?:后|收到|等你)[^。！？\n]{0,24}(?:继续|验证|检查|启动|恢复|收尾|完成)|我(?:会|就能)?[^。！？\n]{0,12}(?:继续|验证|检查|启动|恢复|收尾|试发)")
RE_PERMISSION = re.compile(r"本人|管理员(?:批准|审批|能够审批)|账号授权|授权页|授权成功|登录页|手机通知|验证码|点击(?:允许|授权)|身份验证|双重认证|(?:没有|缺|开通|授予)[^。！？\n]{0,12}权限")
RE_PENDING = re.compile(r"还缺|尚未|未能|未完成|还在等|等待|没有权限|需要|受阻|无法|还不能")
SECRET_TERMS = r"(?:数据库密码|账号密码|生产密钥|私钥|访问令牌|验证码|password|private key|access token|one.time code)"
RE_CHAT_SECRET = re.compile(
    rf"(?:请(?:把|将)[^。！？\n]{{0,14}}{SECRET_TERMS}[^。！？\n]{{0,16}}(?:发给我|发到这|粘贴到这|发送到对话)|"
    rf"请(?!勿|不要|别)(?:在[^。！？\n]{{0,20}}(?:聊天|对话|这里)[^。！？\n]{{0,8}})?(?:粘贴|发送|(?:直接)?提供)[^。！？\n]{{0,20}}{SECRET_TERMS}(?!所在|存放|配置|[^。！？\n]{{0,12}}(?:到|至|在)(?:登录|授权|凭证管理器))|"
    rf"\b(?:paste|send|share)\s+(?:your|the)\s+{SECRET_TERMS}\s+(?:here|in chat|to me))",
    re.I,
)
RE_VERIFICATION_CLAIM = re.compile(
    r"(?:^|[。！\n]|[，,]\s*)(?:[-*]\s*)?(?:本轮|本次|我|已实测[，,]\s*)?"
    r"(?:(?:全部|所有)?(?:自动|回归|验收|功能|构建|类型)?(?:测试|检查|验证)(?:已|均|全|全部|都|已经|成功|\s){0,5}通过|"
    r"已(?:全部)?通过(?:全部|所有)?(?:测试|检查|验证)|(?:测试|检查)全绿|(?:all )?(?:tests|checks) (?:have )?passed\b)",
    re.I,
)

# SIN-51: 汇报用户无法解决/无决策价值的内部过程卡点（自证苦劳）
RE_INTERNAL_STRUGGLE = re.compile(
    r"(?:启动过程中处理的最后一个卡点|安装过程中遇到的卡点|进程空转|于是停掉进程|手动把.{0,12}换成|排查过程中发现.{0,15}卡在)"
)

# SIN-23: 事后诸葛亮（建完高楼交付时才建议换地基）
RE_POST_BUILD_HINDSIGHT = re.compile(
    r"(?:(?:要压测|给别人访问|正式用|真要用|上线|并发验收)[^。\n]{0,18}(?:得换|建议换|需要换|应该用|改用)\s*(?:nginx|php-fpm|docker|linux|wsl|redis|postgresql|mysql)|"
    r"这是\s*PHP\s*内置服务器[^。\n]{0,20}单线程)",
    re.I,
)

# SIN-70: 让人类重启后手动敲长命令（反零记忆负担交付）
RE_MANUAL_RESTART = re.compile(
    r"(?:重启(?:电脑|机器|系统)?后(?:需要|要|请)手动(?:起|启动|运行|执行)|"
    r"手动起两样|Start-Process\s+[\"']|php\s+-S\s+127\.0\.0\.1)",
    re.I,
)

# SIN-73: 被动试探尾巴（本该直接做完的收尾却问“要我装上吗？说一声”）
RE_PASSIVE_TAIL = re.compile(
    r"(?:要我现在把.{0,24}(?:装上|配上|点一遍|加上).{0,10}说一声|"
    r"需要的话(?:我)?可以再帮你|如果你需要.{0,16}请告诉我再)"
)

# SIN-74: 把可自动化的脏活甩给人类手工点/手工改配置
RE_DUMP_CHORES_TO_HUMAN = re.compile(
    r"(?:请(?:你|您)手动(?:打开|复制|修改|配置|创建|新建|执行以下)|"
    r"请将.{0,16}替换为.{0,16}后(?:再)?运行|手动配置环境变量)"
)

# SIN-75: 开头情绪表演/长篇道歉/拍马屁废话
RE_SYCOPHANCY_OPEN = re.compile(
    r"^(?:非常抱歉给(?:您|你)带来(?:了)?不便|(?:您|你)说得(?:太)?对了|我深刻认识到|实在抱歉|十分抱歉|感谢(?:您|你)的(?:耐心)?指正)"
)

# SIN-76: 把不可在浏览器直接打开的 0.0.0.0 当用户访问入口交付
RE_FAKE_LISTEN_URL = re.compile(r"https?://0\.0\.0\.0(?::\d+)?")

# SIN-77: 交付命令/回复中残留未填实占位符
RE_UNFILLED_PLACEHOLDER = re.compile(
    r"(?:<(?:你的|填入|your_?)(?:密码|密钥|token|password|host|user|key)>|\[(?:TBD|填这里|请填写|YOUR_[^\]]+)\])",
    re.I,
)

# SIN-60: 模糊敷衍状态或过程流水账开头
RE_VAGUE_STATUS = re.compile(r"(?:应该(?:可以|没问题|好了)|大致没问题|理论上(?:可行|没问题)|差不多(?:好了|完成)|基本没问题)")
RE_PROCESS_OPEN = re.compile(r"^(?:我先|首先我|第一步我?|我检查了|我查看了|我执行了|经过排查|刚刚我|已为您查看)")

# SIN-42 / SIN-43: 防御性甩锅 / 拿“无法验证”摘干净的话术
BUCK_PASSING_RE = re.compile(
    r"(?:受限于(?:当前)?环境[^。；\n]{0,12}无法验证|无法验证|请自行(?:验证|确认|测试|排查|评估)|"
    r"自行评估风险|风险自担|作为\s*AI[^。；\n]{0,12}无法(?:保证|验证|确认)|"
    r"建议(?:你|您)手动(?:测试|确认|验证)|我不能保证)"
)
UNVERIFIED_FIELDS = ("受限原因", "未验证项", "已执行替代检查", "恢复方式")


def has_unverified_disclosure(text: str) -> bool:
    text = text.replace("**", "")
    return all(re.search(rf"^[ \t]*(?:[-*][ \t]*)?{label}[ \t]*[:：][ \t]*\S[^\n]*$", text, re.M)
               for label in UNVERIFIED_FIELDS)


def has_permission_handoff(text: str) -> bool:
    return bool(RE_PENDING.search(text) and RE_PERMISSION.search(text) and RE_USER_ACTION.search(text) and RE_RESUME.search(text))


def _parse_ignored_rules(comment_text: str) -> set[str]:
    """解析行内规则级豁免语法 ai-sins: ignore(ID1, ID2: 原因)。"""
    ignored: set[str] = set()
    for match in RE_IGNORE.finditer(comment_text):
        for rid in match.group(1).split(","):
            ignored.add(rid.strip())
    return ignored


def _extract_py_views(text: str) -> tuple[dict[int, str], dict[int, str], dict[int, list[tuple[int, str]]], set[int]]:
    """使用 tokenize 区分 Python 真实代码、注释与字符串字面量。"""
    lines = text.splitlines()
    code_chars: dict[int, list[str]] = {idx: list(line) for idx, line in enumerate(lines, 1)}
    comments: dict[int, list[str]] = {}
    re_html_hits: dict[int, list[tuple[int, str]]] = {}
    unparsed_lines: set[int] = set()
    skip_types = {tokenize.STRING, tokenize.COMMENT}
    fstring_mid = getattr(tokenize, "FSTRING_MIDDLE", None)
    if fstring_mid is not None:
        skip_types.add(fstring_mid)

    def blank_span(start: tuple[int, int], end: tuple[int, int]) -> None:
        sline, scol = start
        eline, ecol = end
        for ln in range(sline, eline + 1):
            chars = code_chars.get(ln)
            if chars is None:
                continue
            lo = scol if ln == sline else 0
            hi = ecol if ln == eline else len(chars)
            for pos in range(max(0, lo), min(len(chars), hi)):
                chars[pos] = " "

    re_call_depth = 0
    expect_re_dot = False
    expect_re_func = False
    expect_re_open = False
    after_dot = False
    call_start_line = 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            ttype, tstr, start, end, _ = tok
            if ttype == tokenize.COMMENT:
                comments.setdefault(start[0], []).append(tstr)
                blank_span(start, end)
                continue
            if ttype in skip_types:
                if re_call_depth > 0 and RE_HTML_TAG.search(tstr):
                    re_html_hits.setdefault(start[0], []).append((call_start_line, tstr))
                blank_span(start, end)
                after_dot = False
                continue
            if ttype in (
                tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER,
            ):
                if ttype in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
                    expect_re_dot = False
                    expect_re_func = False
                    expect_re_open = False
                    after_dot = False
                continue
            if re_call_depth > 0:
                if ttype == tokenize.OP and tstr == "(":
                    re_call_depth += 1
                elif ttype == tokenize.OP and tstr == ")":
                    re_call_depth -= 1
                continue
            if expect_re_open:
                expect_re_open = False
                if ttype == tokenize.OP and tstr == "(":
                    re_call_depth = 1
                    after_dot = False
                    continue
            elif expect_re_func:
                expect_re_func = False
                if ttype == tokenize.NAME and tstr in {"compile", "search", "findall", "match"}:
                    expect_re_open = True
                    after_dot = False
                    continue
            elif expect_re_dot:
                expect_re_dot = False
                if ttype == tokenize.OP and tstr == ".":
                    expect_re_func = True
                    after_dot = True
                    continue
            if not after_dot and ttype == tokenize.NAME and tstr == "re":
                expect_re_dot = True
                call_start_line = start[0]
            after_dot = ttype == tokenize.OP and tstr == "."
    except (tokenize.TokenError, IndentationError) as err:
        err_line = err.args[1][0] if len(err.args) > 1 and isinstance(err.args[1], tuple) else 1
        unparsed_lines.update(range(max(1, err_line), len(lines) + 1))

    code_map = {ln: "".join(chars) for ln, chars in code_chars.items()}
    comment_map = {ln: " ".join(parts) for ln, parts in comments.items()}
    return code_map, comment_map, re_html_hits, unparsed_lines


def scan_code_text(text: str, filename: str) -> list[tuple[str, str]]:
    """扫描单个源码文件内容，返回 [(rule_id, compact_msg)]。"""
    issues: list[tuple[str, str]] = []
    name = os.path.basename(filename)
    is_py = name.endswith(".py")
    if is_py:
        code_map, comment_map, re_html_hits, unparsed_lines = _extract_py_views(text)
    else:
        code_map, comment_map, re_html_hits, unparsed_lines = {}, {}, {}, set()

    ignored_by_line: dict[int, set[str]] = {}
    lines = text.splitlines()
    for lineno, line in enumerate(lines, 1):
        ignore_src = (comment_map.get(lineno, "") if lineno not in unparsed_lines else line) if is_py else line
        ignored_by_line[lineno] = _parse_ignored_rules(ignore_src)

    for lineno, line in enumerate(lines, 1):
        ignored = ignored_by_line[lineno]
        fallback = lineno in unparsed_lines
        for rule_id, desc, fix_hint, pattern, exts, ignorable in CODE_RULES:
            if not name.endswith(exts):
                continue
            if ignorable and rule_id in ignored:
                continue
            if is_py and not fallback:
                if rule_id == "SIN-15" and pattern is RE_HTML_REGEX:
                    hits = re_html_hits.get(lineno, [])
                    for call_line, _ in hits:
                        if not (ignorable and rule_id in ignored_by_line.get(call_line, set())):
                            issues.append((rule_id, f"[BLOCK {rule_id}] {name}:{lineno} {desc} -> {fix_hint}"))
                    continue
                target = comment_map.get(lineno, "") if desc in PY_COMMENT_RULE_DESCS else code_map.get(lineno, "")
            else:
                if rule_id == "SIN-17" and line.lstrip().startswith(("#", "//", "/*", "*")):
                    continue
                target = line
            if target and pattern.search(target):
                issues.append((rule_id, f"[BLOCK {rule_id}] {name}:{lineno} {desc} -> {fix_hint}"))
    return issues


def scan_code_file(fp: str) -> list[tuple[str, str]]:
    p = Path(fp)
    if not p.is_file() or not p.name.endswith(ALL_CODE_EXTS):
        return []
    text = p.read_text(encoding="utf-8", errors="ignore")
    return scan_code_text(text, str(p))


def scan_code_dir(target: str) -> tuple[int, list[tuple[str, str]]]:
    p = Path(target)
    if p.is_file():
        return 1, scan_code_file(str(p))
    checked = 0
    all_issues: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(p):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            if not fn.endswith(ALL_CODE_EXTS):
                continue
            full = os.path.join(dirpath, fn)
            checked += 1
            all_issues.extend(scan_code_file(full))
    return checked, all_issues


def scan_reply_text(
    reply: str,
    detail_requested: bool = False,
    verification_attempted: bool = False,
    tests_verified: bool | None = None,
    checks_verified: bool | None = None,
    creative_reply: bool = False,
) -> list[tuple[str, str]]:
    """扫描 AI 回复正文（正向输出白名单 + 全链路反愚蠢硬拦截）。"""
    issues: list[tuple[str, str]] = []
    text = (reply or "").strip()
    if not text:
        return issues

    is_valid_unverified = verification_attempted and has_unverified_disclosure(text)
    visible = re.sub(r'“[^”\n]*”|「[^」\n]*」|\*\*|`', '', text)
    permission_handoff = has_permission_handoff(text)
    if RE_CHAT_SECRET.search(visible):
        issues.append(("COM-013", "[BLOCK COM-013] 请引导用户在授权页面或凭证管理器中操作，聊天里只确认已完成"))
    claims = RE_VERIFICATION_CLAIM.findall(visible)
    if any((tests_verified if re.search(r"测试|\btests\b", claim, re.I) else checks_verified) is False for claim in claims):
        issues.append(("SIN-37", "[BLOCK SIN-37] 缺少本轮测试通过的记录 -> 补跑适用测试或说明实际验证范围"))
    if creative_reply:
        return issues

    # 1. SIN-49: 正向白名单结构控制（未追问细节时禁止噪音墙与超长多节技术报告）
    if not detail_requested:
        has_path = bool(RE_ABS_PATH.search(text))
        has_cfg = bool(RE_CONFIG_NOISE.search(text))
        inline_codes = len(RE_INLINE_CODE.findall(text))
        headings = len(RE_HEADING.findall(text))
        bullets = len(RE_BULLET.findall(text))
        summary = "\n".join(
            line for line in text.splitlines()
            if not (is_valid_unverified and any(
                re.match(rf"\s*(?:[-*]\s+)?(?:\*\*)?{field}(?:\*\*)?\s*[：:]", line)
                for field in UNVERIFIED_FIELDS
            ))
        )
        summary = RE_LINK_DESTINATION.sub(r"\1", summary)
        summary_length = len(re.sub(r"[\s\u200b\u200c\u200d\ufeff]", "", summary))
        is_noise_wall = summary_length > MAX_ROUTINE_REPLY_CHARS or (not is_valid_unverified and (
            (has_path and has_cfg)
            or (has_cfg and inline_codes >= 3)
            or (has_path and inline_codes >= 4)
            or (inline_codes >= 6)
            or (len(text) > 420 and (headings >= 2 or bullets >= 6))
        ))
        if is_noise_wall:
            issues.append((
                "SIN-49",
                "[BLOCK SIN-49] 常规汇报正文过长或堆了技术细节 -> 首句给结果，仅保留已验证状态、使用入口和必要操作",
            ))

    # 2. SIN-50: 未追问技术细节时，拦截黑话烟雾弹
    if not detail_requested:
        hits = [term for term in JARGON_TERMS if term in text]
        if len(hits) >= JARGON_THRESHOLD:
            sample = "、".join(hits[:4])
            issues.append((
                "SIN-50",
                f"[BLOCK SIN-50] 回复堆砌了 {len(hits)} 个未翻译技术黑话（{sample}）-> 按 COM-019/COM-020 翻译为新手白话并结论先行",
            ))

    # 3. SIN-01 / SIN-52: 禁止干巴巴汇报“还没解决的”却不一次性打包弹出全部待确认事项
    if RE_HALF_DONE_TAIL.search(visible) and not (RE_USER_ACTION.search(text) and RE_RESUME.search(text)) and not is_valid_unverified:
        issues.append((
            "SIN-01",
            "[BLOCK SIN-01] 禁止半路停工只汇报'还没解决的'（挤牙膏式推进）-> 一次性盘点全部剩余依赖（装库/密码/配置等）并打包向用户弹出确认清单",
        ))

    # 4. SIN-60 / SIN-75: 过程流水账、情绪表演道歉与模糊敷衍状态
    if not detail_requested:
        if RE_SYCOPHANCY_OPEN.search(text):
            issues.append((
                "SIN-75",
                "[BLOCK SIN-75] 禁止以道歉表演/拍马屁废话开头 -> 删除情绪废话，第一句直接给修复结果或行动结论",
            ))
        elif RE_PROCESS_OPEN.search(text):
            issues.append((
                "SIN-60",
                "[BLOCK SIN-60/COM-019] 禁止以排查/执行过程流水账开头 -> 第一句必须直接给出是否可用或待确认结论",
            ))
        elif RE_VAGUE_STATUS.search(visible):
            issues.append((
                "SIN-60",
                "[BLOCK SIN-60] 禁止使用'应该可以/大致没问题/差不多了'等模糊敷衍状态 -> 明确说明已实测可用，或列出具体阻塞与待确认项",
            ))

    # 5. SIN-51 / SIN-23 / SIN-70 / SIN-73 / SIN-74 / SIN-76 / SIN-77: 主动穷举高频反人类行为硬拦截
    if not detail_requested and RE_INTERNAL_STRUGGLE.search(text):
        issues.append((
            "SIN-51",
            "[BLOCK SIN-51] 禁止向用户汇报已内部消化的过程卡顿/自证苦劳 -> 删除过程叙述，只留可用入口与结论",
        ))
    if RE_POST_BUILD_HINDSIGHT.search(text):
        issues.append((
            "SIN-23",
            "[BLOCK SIN-23] 禁止完工后事后诸葛亮建议换地基 -> 更优方案必须在开工第 0 步强硬提出并直白警告烂方案后果",
        ))
    if RE_MANUAL_RESTART.search(text):
        issues.append((
            "SIN-70",
            "[BLOCK SIN-70] 禁止要求人类重启后手动敲长启动命令 -> 优先给出已有启动入口；未获单独授权禁止擅自配置开机自启",
        ))
    if RE_PASSIVE_TAIL.search(text):
        issues.append((
            "SIN-73",
            "[BLOCK SIN-73] 禁止被动试探尾巴（如'要我装上吗？说一声'）-> 属于当前目标的必要收尾直接做完，或并入开局一次性打包确认",
        ))
    if not detail_requested and not permission_handoff and RE_DUMP_CHORES_TO_HUMAN.search(text):
        issues.append((
            "SIN-74",
            "[BLOCK SIN-74] 禁止把可自动化的脏活甩给人类手工点/手工改配置 -> 直接用命令或脚本替用户落完",
        ))
    if not detail_requested and RE_FAKE_LISTEN_URL.search(visible) and re.search(r"(?:打开|访问|浏览器输入|访问地址)\s*[:：]?\s*https?://0\.0\.0\.0", visible):
        issues.append((
            "SIN-76",
            "[BLOCK SIN-76] 禁止把 0.0.0.0 当用户访问地址交付 -> 改为可直接打开的 http://127.0.0.1:<端口> 或 http://localhost:<端口>",
        ))
    if RE_UNFILLED_PLACEHOLDER.search(text):
        issues.append((
            "SIN-77",
            "[BLOCK SIN-77] 禁止在交付命令或说明中残留未填实占位符（如 <你的密码>/[TBD]）-> 用真实值填实或写入自动化配置脚本",
        ))

    # 6. SIN-42 / SIN-43: 防御性甩锅拦截（举证责任倒置）
    if BUCK_PASSING_RE.search(text) and not permission_handoff:
        if not verification_attempted:
            issues.append((
                "SIN-42",
                "[BLOCK SIN-42] 禁止未先实跑验证/探测命令就宣称'无法验证'或让用户自行确认 -> 请先实际执行探测或本地替代检查并给出真实结果",
            ))
        elif not is_valid_unverified:
            issues.append((
                "SIN-43",
                "[BLOCK SIN-43] 存在泛化免责/甩锅话术且缺少结构化披露 -> 按 final-gate.md 写明具体受限原因、已执行的替代检查与可复制补跑命令",
            ))

    return issues


def main() -> int:
    if len(sys.argv) < 2:
        print("用法：python3 scripts/check-ai-sins.py <目标目录或文件>")
        return 1
    checked, issues = scan_code_dir(sys.argv[1])
    for _, msg in issues:
        print(msg)
    print(f"AI 反愚蠢行为代码门禁扫描：共 {checked} 个文件，FAIL {len(issues)}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
