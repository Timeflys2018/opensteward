# Spec Delta

## MODIFIED Requirements

### Requirement: 通知内容只包含结论

系统 MUST 只投递任务的结论（以及必要的来源与时间），MUST NOT 把任务运行过程中的工具调用、重试、截图塞进目标会话。

#### Scenario: 过程留在任务会话
- **WHEN** 任务运行中调用了 20 次工具
- **THEN** 目标会话里只有一条结论消息；工具调用明细 MUST 只存在于 `web:{owner}:cron:{job_id}` 会话与运行历史里
