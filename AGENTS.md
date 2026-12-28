# AGENTS.md

## 0. 优先级与适用范围

- 本文件是根约束。子目录中的 `AGENTS.md` 可以增加更具体的规则；冲突时优先遵循更近的 `AGENTS.md`，但不得放宽安全、密钥、不可逆操作和本文件的硬红线。
- 编辑某个目录前，先读最近的 `AGENTS.md`。
- 保留无关的工作树改动；**NEVER** revert 或 rewrite 不是你做的编辑。
- 默认不改变公共行为、文件格式或 API，除非任务明确要求。

## 1. 项目与工具链

- Python 版本：**3.11**。代码必须兼容 3.11，**不使用 3.12+ 语法**。
- 依赖管理：使用 `uv` 和 `pyproject.toml`。**NEVER** 使用 `pip` 或 `requirements.txt`。
- 添加依赖用 `uv add <package>`，移除用 `uv remove`。**NEVER** 用 `uv pip` 管理依赖。
- 修改依赖或工具设置前，先读 `pyproject.toml`。
- 运行应用：`uv run fastapi dev main.py`。
- 运行 Python 命令和工具：使用 `uv run`。
- 分支：从 `main` 创建 `feature/<name>`。

## 2. Python 编码规范

- 公共函数和方法 **MUST** 有类型注解，包括返回类型。
- 使用 Python 3.11 内置泛型：`list[str]`、`dict[str, Any]`，**NOT** `typing.List`。
- 路径管理 **MUST** 使用 `pathlib`，**NEVER** 使用 `os.path`。
- 字符串格式化优先使用 f-string，而非 `str.format()` 或 `%`。
- 遵循 EAFP：通过异常处理而不是预先检查条件来处理错误。
- 每个公共函数和方法 **MUST** 写 Google 风格 docstring。
- 请求体 **MUST** 用 Pydantic v2 `BaseModel` 校验，字段要有显式类型和 `Field(...)` 描述。
- 执行 I/O 的路由处理器 **MUST** 是 `async def`。
- **NEVER** 在 async 函数中调用阻塞库，如 `requests` 或 `time.sleep`；**ALWAYS** 使用 `httpx` 或 `asyncio.sleep`。
- 在可读性允许时使用惯用 Python，如简单推导式和生成器；但**不要用装饰器或元编程掩盖控制流**。复杂推导按第 3 节改为普通循环。

## 3. 可读性优先（硬约束）

- **Readability is more important than cleverness.** 两种实现都正确时，**MUST** 选择更直白、步骤更少、变量名更明确的那种。
- **NEVER** 为了“优雅”“复用”“未来可能需要”引入不必要的抽象层、工厂类、装饰器、元类、动态属性、`getattr` 魔法、复杂泛型或代码生成。除非任务明确要求，或项目现有代码已经强制使用。
- **NEVER** 写超过 3 层的嵌套（`if` / `for` / `try`）。**MUST** 用早返回、守卫条件、提取小函数来降低嵌套。
- **NEVER** 写一行超长链式调用、复杂列表推导、嵌套三元表达式。复杂推导 **MUST** 改成普通 `for` 循环，并给中间结果起明确变量名。
- **MUST** 使用完整、描述性的变量名和函数名。禁止 `x`、`tmp`、`data2`、`handle`、`process` 这类含糊命名；短作用域循环变量如 `i`、`item` 除外。
- **MUST** 每个函数只做一件事。函数体 **SHOULD** ≤ 40 行，参数 **SHOULD** ≤ 5 个。
- **MUST** 使用显式控制流。**SHOULD** 避免嵌套 `lambda`、`*args/**kwargs` 透传、动态拼接代码、过度使用装饰器改变函数行为。
- **MUST** 在非显然逻辑处写注释解释“为什么”，而不是“做了什么”。注释 **MUST** 用直白语言，禁止只写“处理数据”“调用接口”这种废话。
- **MUST** 为新增逻辑附带一个“新人可读”的测试用例，展示典型输入和输出，测试本身也要直白。
- 代码审查 **MUST** 回答一个问题：“一个不熟悉这个模块的工程师，能否在 5 分钟内读懂主路径？”如果不能，**MUST** 重写，而不是加更多注释掩盖复杂度。

反例：

```python
result = [f(x) for x in items if (y := g(x)) and h(y)]
```

正例：

```python
result = []
for item in items:
    processed = transform(item)
    if not is_valid(processed):
        continue
    result.append(processed)
```

## 4. 反过度设计

- **NEVER** 为一个当前只有一个调用点的逻辑提前抽接口、基类或插件机制。
- **NEVER** 用“设计模式”包装简单逻辑；简单 `if/else` 能解决就不要上策略类。
- **NEVER** 写“聪明”的一行代码来替代三行直白代码。
- **MUST** 优先写直线型代码：输入 → 校验 → 处理 → 输出。
- **MUST** 让数据流显式可见：中间变量要有名字，不要藏在链式调用里。

## 5. Agent 行为

### 计划与范围

- 改动涉及超过 3 个文件时，先给出计划并等待确认，再编辑。
- 需求有歧义时先问澄清问题，不要猜。
- 保持 diff 小而聚焦于请求；不要重构无关代码。
- 提出改动前先读相关代码和测试；**不要编辑没有读过的文件**。
- 同一方法失败两次后，停止并询问，不要尝试越来越侵入的 workaround。

### 验证与诚实报告

- 报告任务完成前，运行相关测试、linter 和类型检查；如实报告失败。
- 如实报告失败测试、跳过的步骤和未验证的声明；**没有证据不要声称成功**。
- **NEVER** 删除、跳过或放宽失败测试来让它通过；修根因。
- 修根因，而不是用 workaround 或静默 warning 掩盖症状。
- 不为让检查通过而添加 lint 或 type suppression；修底层问题。
- 使用库 API 前，在已安装版本或文档中验证；**不要发明函数**。
- **NEVER** 硬编码值或特判输入来满足测试。

## 6. 测试

- 每个行为变更和 bug 修复都要新增或更新测试。
- 修 bug 前，先写一个能复现 bug 的失败测试。
- 多写快速单元测试，少写集成测试，少量端到端测试。
- 只 mock 外部边界（网络、时钟、文件系统）；其他协作者使用真实对象。
- 测试必须确定性：没有控制就不要使用真实时间、随机性或网络。
- 测试必须独立；不共享可变状态，不依赖执行顺序。
- 测试结构为 arrange、act、assert；每个测试只验证一个行为。
- 用小工厂构造测试数据，不要用大型共享 fixture。
- flaky test 视为 bug：找原因，不要加 retries 或 sleeps。
- snapshot 测试只用于小而稳定的输出，并认真 review snapshot diff。
- 测试公共行为，而不是私有函数或实现细节。
- 断言要足够具体，行为破坏时测试必须失败。

## 7. Git 与 Pull Request

- 提交信息使用 Conventional Commits：`feat:`、`fix:`、`docs:`、`refactor:`、`test:`、`chore:`；破坏性变更用 `!` 或 `BREAKING CHANGE` footer 标记。
- commit subject 用祈使语气，72 字符以内。
- 每个 commit 是一个逻辑变更，能构建并通过测试。
- PR 要小而聚焦于一个变更。
- PR 描述中说明动机、方法和测试。
- 只有 CI 绿色且 diff 已自审后才开 PR。
- 提交前运行 lint、类型检查和测试。
- 默认只 stage changes 供 review；未经要求**不 commit 到 `main`，也不 push**。
- **NEVER** force-push 共享分支，**NEVER** 重写已发布历史。
- 不要 amend 或 rebase 已经 push 到共享分支的 commit。
- 除非明确指示，**NEVER** 用 `--no-verify` 绕过 commit hooks 或签名。
- **NEVER** 提交 secrets、构建产物或大二进制文件；用 `.gitignore` 排除。
- 将构建产物、本地 env 文件、编辑器文件加入 `.gitignore`，不要提交。

## 8. 安全

- 从环境变量或 secret manager 加载 secrets；**NEVER** 硬编码，**NEVER** 读取、打印或提交 secrets、`.env` 文件或凭据。
- 使用参数化查询和安全 API；**NEVER** 用字符串拼接用户输入来构造 SQL、shell 命令或 HTML。
- 每个受保护操作都必须在服务端执行认证和授权。
- 固定依赖版本，提交 lockfile，新增包前先 review。
- 授予最小必要权限。

## 9. 变更边界

- 新增生产依赖前先询问；优先使用标准库和已有依赖。
- 不编辑 generated 或 vendored 文件；改源文件并重新生成。
- 改动严格限制在请求任务内。
- 不改变公共行为、文件格式或 API，除非任务明确要求。
- 保留无关工作树改动；**NEVER** revert 或 rewrite 不是你做的编辑。
- 不编辑没有读过的文件；提出改动前先读相关代码和测试。

//]: # (## Project Setup and Management)

[//]: # ()
[//]: # (- Python version: 3.11. Don't use newer syntax.)

[//]: # (- Dependency management: `uv` and `pyproject.toml`. Never use `pip`)

[//]: # (  or a `requirements.txt` file.)

[//]: # (- Add a dependency with `uv add <package>`. Never use `uv pip`)

[//]: # (  for dependencies.)

[//]: # (- Run the app with `uv run fastapi dev main.py`.)

[//]: # (- Branch from `main` as `feature/<name>` and use Conventional Commits.)

[//]: # (- Stage changes for review. Don't commit to `main` or push without)

[//]: # (  being asked.)

[//]: # ()
[//]: # (## Coding Conventions)

[//]: # ()
[//]: # (- Type-hint public functions and methods, including their return types.)

[//]: # (- Use `pathlib` for path management. Don't use `os.path`.)

[//]: # (- Prefer f-strings over `str.format&#40;&#41;` or `%` formatting.)

[//]: # (- Follow EAFP: handle exceptions rather than checking conditions up front.)

[//]: # (- Write Google-style docstrings for every public function and method.)

[//]: # (- Validate request bodies with Pydantic models.)

[//]: # (- Embrace idiomatic Python like comprehensions, generators, and decorators.)

[//]: # (## Modern Python Conventions)

[//]: # (- Python: >= 3.11. Use built-in generics &#40;`list[str]`, `dict[str, Any]`&#41;, NOT `typing.List`.)

[//]: # (- Validation: ALWAYS use Pydantic v2 `BaseModel` with explicit field types and `Field&#40;...&#41;` descriptions.)

[//]: # (- Async Paradigm:)

[//]: # (  - Route handlers performing I/O MUST be `async def`.)

[//]: # (  - NEVER call blocking libraries &#40;like `requests` or `time.sleep`&#41; inside async functions. ALWAYS use `httpx` or `asyncio.sleep`.)

[//]: # (## Readability First &#40;可读性优先，硬约束&#41;)

[//]: # ()
[//]: # (- **Readability is more important than cleverness.** 如果两种实现都正确，)

[//]: # (  **MUST** 选择更直白、步骤更少、变量名更明确的那种。)

[//]: # (- **NEVER** 为了“优雅”“复用”“未来可能需要”引入不必要的抽象层、)

[//]: # (  工厂类、装饰器、元类、动态属性、`getattr` 魔法、复杂泛型或代码生成。)

[//]: # (  除非任务明确要求，或项目现有代码已经强制使用。)

[//]: # (- **NEVER** 写超过 3 层的嵌套（`if` / `for` / `try`）。)

[//]: # (  **MUST** 用早返回、守卫条件、提取小函数来降低嵌套。)

[//]: # (- **NEVER** 写一行超长链式调用、复杂列表推导、嵌套三元表达式。)

[//]: # (  复杂推导 **MUST** 改成普通 `for` 循环，并给中间结果起明确变量名。)

[//]: # (- **MUST** 使用完整、描述性的变量名和函数名。)

[//]: # (  禁止 `x`、`tmp`、`data2`、`handle`、`process` 这类含糊命名；)

[//]: # (  短作用域循环变量如 `i`、`item` 除外。)

[//]: # (- **MUST** 每个函数只做一件事。)

[//]: # (  函数体 **SHOULD** ≤ 40 行，参数 **SHOULD** ≤ 5 个。)

[//]: # (- **MUST** 使用显式控制流。)

[//]: # (  **SHOULD** 避免嵌套 `lambda`、`*args/**kwargs` 透传、动态拼接代码、)

[//]: # (  过度使用装饰器改变函数行为。)

[//]: # (- **MUST** 在非显然逻辑处写注释解释“为什么”，而不是“做了什么”。)

[//]: # (  注释 **MUST** 用直白语言，禁止只写“处理数据”“调用接口”这种废话。)

[//]: # (- **MUST** 为新增逻辑附带一个“新人可读”的测试用例，)

[//]: # (  展示典型输入和输出，测试本身也要直白。)

[//]: # (- 代码审查 **MUST** 回答一个问题：)

[//]: # (  “一个不熟悉这个模块的工程师，能否在 5 分钟内读懂主路径？”)

[//]: # (  如果不能，**MUST** 重写，而不是加更多注释掩盖复杂度。)

[//]: # (## Anti-Overengineering &#40;反过度设计&#41;)

[//]: # ()
[//]: # (- **NEVER** 为一个当前只有一个调用点的逻辑提前抽接口、基类或插件机制。)

[//]: # (- **NEVER** 用“设计模式”包装简单逻辑；简单 `if/else` 能解决就不要上策略类。)

[//]: # (- **NEVER** 写“聪明”的一行代码来替代三行直白代码。)

[//]: # (- **MUST** 优先写直线型代码：输入 → 校验 → 处理 → 输出。)

[//]: # (- **MUST** 让数据流显式可见：中间变量要有名字，不要藏在链式调用里。)

[//]: # ()
[//]: # (## Agent behavior)

[//]: # ( )
[//]: # (- For changes touching more than three files, outline the plan and wait for confirmation before editing.)

[//]: # (- Ask a clarifying question when requirements are ambiguous instead of guessing.)

[//]: # (- Keep diffs small and focused on the request; do not refactor unrelated code.)

[//]: # (- Run the relevant tests, linter and type checker before reporting a task as done, and report failures honestly.)

[//]: # (- Never delete, skip or loosen a failing test to make it pass; fix the cause.)

[//]: # (- Do not add new dependencies without explicit approval; prefer the standard library and existing packages.)

[//]: # (- Do not edit generated or vendored files; change the source and regenerate.)

[//]: # (- Never read, print or commit secrets, .env files or credentials.)

[//]: # (- Read the relevant code and tests before proposing a change; do not edit files you have not read.)

[//]: # (- Fix the root cause rather than suppressing the symptom with a workaround or silenced warning.)

[//]: # (- Do not add lint or type suppressions to get a clean run; fix the underlying issue.)

[//]: # (- Report failing tests, skipped steps and unverified claims plainly; never claim success without evidence.)

[//]: # (- Verify library APIs in the installed version or its docs before using them; do not invent functions.)

[//]: # (- Do not change public behavior, file formats or APIs unless the task asks for it.)

[//]: # (- Never hardcode values or special-case inputs to satisfy a test.)

[//]: # (- If an approach fails twice, stop and ask instead of trying increasingly invasive workarounds.)

[//]: # (- Before editing a directory, read the nearest AGENTS.md and follow it over the root file where they differ.)

[//]: # (- Preserve unrelated working tree changes. Never revert or rewrite edits you did not make.)

[//]: # ( )
[//]: # (## Testing)

[//]: # ( )
[//]: # (- Add or update tests for every behavior change and bug fix.)

[//]: # (- For bug fixes, write a failing test that reproduces the bug before fixing it.)

[//]: # (- Prefer many fast unit tests, fewer integration tests and a small number of end-to-end tests.)

[//]: # (- Mock only external boundaries &#40;network, clock, filesystem&#41;; use real collaborators otherwise.)

[//]: # (- Keep tests deterministic: no real time, randomness or network without control.)

[//]: # (- Keep tests independent; no shared mutable state or required execution order.)

[//]: # (- Structure tests as arrange, act, assert with one behavior per test.)

[//]: # (- Build test data with small factories instead of large shared fixtures.)

[//]: # (- Treat a flaky test as a bug: find the cause instead of adding retries or sleeps.)

[//]: # (- Use snapshot tests only for small stable outputs and review snapshot diffs carefully.)

[//]: # (- Test public behavior rather than private functions or implementation details.)

[//]: # (- Make assertions specific enough that the test fails if the behavior breaks.)

[//]: # ( )
[//]: # (## Git and pull requests)

[//]: # ( )
[//]: # (- Write commit messages in Conventional Commits format &#40;feat:, fix:, docs:, refactor:, test:, chore:&#41; and mark breaking changes with ! or a BREAKING CHANGE footer.)

[//]: # (- Keep pull requests small and focused on one change.)

[//]: # (- Write commit subjects in the imperative mood, 72 characters or fewer.)

[//]: # (- Never force-push to shared branches and never rewrite published history.)

[//]: # (- Run lint, type check and tests before committing.)

[//]: # (- Never commit secrets, build output or large binaries.)

[//]: # (- Describe motivation, approach and testing in the pull request description.)

[//]: # (- Make each commit one logical change that builds and passes tests.)

[//]: # (- Do not amend or rebase commits that are already pushed to a shared branch.)

[//]: # (- Add build output, local env files and editor files to .gitignore instead of committing them.)

[//]: # (- Open pull requests only when CI is green and the diff is self-reviewed.)

[//]: # (- Never bypass commit hooks or signing with --no-verify unless explicitly instructed.)

[//]: # ( )
[//]: # (## Security)

[//]: # ( )
[//]: # (- Load secrets from environment variables or a secret manager; never hardcode them.)

[//]: # (- Use parameterized queries and safe APIs; never build SQL, shell commands or HTML by string concatenation with user input.)

[//]: # (- Enforce authentication and authorization on the server for every protected operation.)

[//]: # (- Pin dependency versions, commit lockfiles and review new packages before adding them.)

[//]: # (- Grant the minimu)

[//]: # ()
[//]: # (## Code Style)

[//]: # ()
[//]: # (## Python workflow)

[//]: # ()
[//]: # (- Use `uv add` and `uv remove` for dependencies. Do not use pip.)

[//]: # (- Run Python commands and tools with `uv run`.)

[//]: # (- Read `pyproject.toml` before changing dependencies or tool settings.)

[//]: # ()
[//]: # (## Change boundaries)

[//]: # ()
[//]: # (- Ask before adding a production dependency.)

[//]: # (- Do not edit generated files or secrets.)

[//]: # (- Keep changes limited to the requested task.)

[//]: # ()
