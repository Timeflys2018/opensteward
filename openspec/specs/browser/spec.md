# browser Specification

## Purpose

定义产品如何真的在网页上办事：用本机浏览器打开页面、读内容、留证，并把"会改状态的动作"挡在审批之后。判据是模型能不能靠这些工具把一件网页上的事做完，而不是"我们有个浏览器"。

## Requirements

### Requirement: 浏览器能力必须来自本机浏览器

系统 MUST 使用本机已安装的浏览器（当下是 Chrome）的能力，MUST NOT 要求用户为了用产品再装一套浏览器运行时。

#### Scenario: 有本机浏览器
- **WHEN** 用户首次调用任意 `browser_*` 工具
- **THEN** 系统惰性启动一个本机浏览器实例（独立 profile，调试端口绑回环），调用完成后该实例继续复用

#### Scenario: 没有可用的浏览器
- **WHEN** 本机找不到可用的浏览器
- **THEN** 工具 MUST 返回可读错误并指出如何指定可执行文件；MUST NOT 假装成功或静默降级

### Requirement: 页面内容必须可读且可截断

系统 MUST 能返回页面的标题、最终 URL 与正文文本；正文超过上限时 MUST 截断并说明。

#### Scenario: 打开正常页面
- **WHEN** 模型打开一个可访问的 URL
- **THEN** 返回标题、最终 URL 与正文；正文超过上限时标注"已截断"并给出原长度

#### Scenario: 页面打不开
- **WHEN** URL 非法、DNS 失败或超时
- **THEN** 返回可读原因（含原始错误码），MUST NOT 只回一句"失败了"

### Requirement: 操作必须可取证

系统 MUST 能把当前页面截成图片并落到数据根，返回可读的路径与字节数。

#### Scenario: 截图留证
- **WHEN** 模型要求截图
- **THEN** 系统保存 PNG 到数据根下的截图目录并返回路径；文件 MUST 是合法 PNG

#### Scenario: 截图不能无限堆积
- **WHEN** 截图数量超过保留上限
- **THEN** 系统 MUST 删除最旧的，保留最近若干张

### Requirement: 会改页面状态的动作必须走审批

系统 MUST 让会改变页面状态或产生外部影响的动作经过审批层；MUST NOT 让后台任务在没有预授权时执行这类动作。

#### Scenario: 首版只读
- **WHEN** 首版工具面只包含只读能力（打开、读取、检索、定位、列页、截图）
- **THEN** 这些工具 MUST 标记为无副作用；写入类动作 MUST NOT 出现在首版工具面

#### Scenario: 后台使用浏览器
- **WHEN** 后台任务调用浏览器工具
- **THEN** 与其它工具一样受任务级预授权约束；未命中时 MUST 以 `needs_approval` 收尾

### Requirement: 验证码与二次验证交回用户

系统 MUST 在遇到人机校验或二次验证时停止并交回控制权。

#### Scenario: 遇到验证码
- **WHEN** 页面出现验证码、人机校验或二次身份验证
- **THEN** 系统 MUST 截图、说明需要用户接手，并保留同一浏览器实例与标签页供用户继续；MUST NOT 尝试自动绕过

### Requirement: 浏览器实例必须可关停

系统 MUST 在自身关闭时终止它启动的浏览器实例，MUST NOT 留下孤儿进程。

#### Scenario: 产品关闭
- **WHEN** 产品关闭
- **THEN** 由它启动的浏览器 MUST 被终止；MUST NOT 留下占用端口的残留进程
