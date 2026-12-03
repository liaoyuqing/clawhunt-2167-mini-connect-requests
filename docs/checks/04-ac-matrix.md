# AC 覆盖矩阵（2167）

运行方式：`python -m pytest -q`，全量输出见 `docs/checks/01-pytest-full.txt`（106 passed）。

## AC1 提交 / 重复 409 / 本企业 422 / 第 11 条 429 / 撤回，pytest 全通过

| 场景 | 用例 | 断言要点 |
| --- | --- | --- |
| 提交成功 | `tests/test_submit_create.py::test_create_returns_public_payload` | 201、字段集合、资源与对方企业、时间戳 |
| 提交落库 | `tests/test_submit_create.py::test_create_persists_request_with_tenant_columns` | org_id/site_id/created_by/lead_id 等列值 |
| 重复 409 | `tests/test_submit_rules.py::test_duplicate_active_request_returns_409` | 409 `DUPLICATE_ACTIVE_REQUEST`、details.resource_id、线索只调一次 |
| 进行中仍拦截 | `tests/test_submit_rules.py::test_following_status_still_blocks_duplicate` | 状态 `following` 时仍 409 |
| 本企业 422 | `tests/test_submit_rules.py::test_submit_own_resource_returns_422` | 422 `OWN_RESOURCE`、不落库、不调线索、不写事件 |
| 本企业判定来自库 | `tests/test_submit_rules.py::test_own_org_is_read_from_database_not_token` | 令牌不带 org，仍判本企业 |
| 第 11 条 429 | `tests/test_daily_limit.py::test_eleventh_submission_returns_429` | 429 `DAILY_LIMIT_EXCEEDED`、Retry-After、不落库 |
| 额度跨日 | `tests/test_daily_limit.py::test_limit_resets_at_local_midnight` | UTC+8 零点前后 429 -> 201 |
| 撤回 | `tests/test_withdraw.py::test_withdraw_returns_200_and_public_payload` | 200、状态 withdrawn、withdrawn_at 落库 |
| 撤回非法态 | `tests/test_withdraw.py::test_withdraw_finished_status_returns_409` | connected/closed 均 409 |
| 撤回归属 | `tests/test_withdraw.py::test_withdraw_other_users_request_returns_404` | 非本人 404 且原记录不变 |

## AC2 响应不含双方联系方式字段、无手机号模式文本

| 用例 | 断言要点 |
| --- | --- |
| `tests/test_contract.py::test_create_response_has_no_contact_fields` | 响应 key 白名单 + 全量 JSON 跑联系方式正则 |
| `tests/test_contract.py::test_list_response_has_no_contact_fields` | 列表结构与值均无联系方式 |
| `tests/test_contract.py::test_withdraw_response_has_no_contact_fields` | 撤回响应同样干净 |
| `tests/test_contract.py::test_error_responses_have_no_contact_fields` | 401/404/422x3/409/429 全扫 |
| `tests/test_contract.py::test_validation_error_never_echoes_request_body` | 校验错误不回显手机号/枚举原值 |
| `tests/test_contract.py::test_stored_contact_text_is_redacted_on_read` | 库里已存联系方式在出参被替换为 `[已隐藏]` |
| `tests/test_submit_rules.py::test_intent_with_contact_info_returns_422` | 手机/座机/400/境外/邮箱/微信/QQ 七类入参拦截 |

## AC3 提交后线索桩被调用、outbox 出现 resource.connect_requested

| 用例 | 断言要点 |
| --- | --- |
| `tests/test_submit_create.py::test_create_calls_lead_stub_once_with_reference_data` | 桩调用 1 次，参数含双方企业/用户/资源/期望方式/诉求 |
| `tests/test_submit_create.py::test_create_writes_connect_requested_outbox_event` | 事件类型、聚合、org/site、payload、published_at |
| `tests/test_submit_create.py::test_lead_failure_keeps_request_and_queues_event` | 线索失败不回滚，事件留待重试且 lead_sync=queued |

## 防假通过（变异验证）

对实现做 6 处破坏性变异（关联系方式检测、删额度判断、不调线索桩、改事件类型、出参不脱敏、撤开放宽），
`docs/checks/05-mutation.txt` 记录每处均被对应用例捕获（exit=1）。

