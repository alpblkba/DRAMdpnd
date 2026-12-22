# Behavior model

Version: 0.2 (draft)

The behavior model represents what a memory system did during one run. Observers fill it, the reference replay derives part of it, and every episode, measure and comparison reads from it. Storage formats are an implementation detail below this contract.

## Layers and scales

A layer says where in the system a behavior happens. A scale says how aggregated the view of it is. The two are independent axes.

| Layer | Content | Main identifier |
| --- | --- | --- |
| 1. Stimulus and frontend | Workload elements, frontend acceptance, LLC and MSHR transformation | Stimulus ID |
| 2. Request lifecycle | Acceptance, first and last command, depart, completion | Instance ID |
| 3. Controller | Buffers, write mode, scheduling decisions | Event ID |
| 4. Commands | Issued device commands and their addresses | Event ID |
| 5. Device state | Bank state, open rows, timing state, in-DRAM counters | Derived by the reference replay |
| 6. Mechanism state | State and events declared by a mechanism module | Event ID |

Scales, from most to least aggregated, are experiment, distribution, episode, request, command and state. A user moves from one scale to the next lower one, and the relation kind of every link stays visible.

## Resources

Resources are logical coordinates taken from the address vector: channel, rank, bank group, bank, row and column. They do not describe physical die geometry, and the same address need not map to the same coordinates in two artifacts. Controller buffers and mechanism instances (a counter table, a priority queue, a back-off state machine) are also resources.

## Time

Every event records its native clock domain and the cycle count `clk` in that domain. `t_ns` is derived from the domain's period in the resolved configuration and is recorded with the values it used. If the period is unknown, `t_ns` is null and every measure that needs time reports `not_modeled`.

In PRACLeak (`c4809a8`), controller plugins keep their own `m_clk` and increment it once per `update` call. The controller calls every plugin on every tick, so the plugin clock equals the controller tick count. Each adapter verifies this for its tree.

Events in the same cycle are ordered by the controller's tick sequence, which the adapter declares. In `PRACDRAMController::tick` of PRACLeak the sequence is:

1. Increment the clock.
2. Complete at most one read from the head of the pending queue.
3. Tick the refresh manager and the scheduler.
4. Enqueue `PREA` and `RFMab` requests if ABO recovery is about to start.
5. Select a request.
6. Update the row policy, then every plugin in configured order.
7. Issue the selected command and update `depart` or the buffers.

Plugins therefore see a command in the same cycle, before it is issued.

## Events

Every event carries its event ID, clock domain, `clk` and `t_ns`. The fields below are the minimum per kind.

| Layer | Event | Fields |
| --- | --- | --- |
| 1 | `accepted` | Stimulus ID, instance ID, frontend and controller cycle |
| 1 | `rejected` | Stimulus ID; repeated for each rejected attempt |
| 1 | `dropped` | Stimulus ID; only for frontends that drop rejected records |
| 2 | `arrive` | Instance ID and the native `arrive` value |
| 2 | `first_command`, `last_command` | Instance ID and the command event ID |
| 2 | `depart_set` | Instance ID and the native `depart` value |
| 2 | `completed` | Instance ID and how completion was reached |
| 2 | `forwarded` | Instance ID; completed without a device command |
| 3 | `write_mode` | New mode |
| 3 | `buffer_occupancy` | Buffer name and size; needs a queue observer |
| 4 | `command` | Command name, address vector, instance ID or the `internal` flag |
| 5 | `bank_state`, `counter_state` | Derived values with the replay rule ID |
| 6 | Mechanism events | Declared by the [mechanism module](mechanism-module.md) |

### Request lifecycle details from source

These points come from PRACLeak's `PRACDRAMController` (`c4809a8`) and are verified for that tree only.

- `arrive` is the controller cycle at which `send` enqueued the request.
- A read whose address matches a queued write is forwarded. It is placed in the pending queue with `depart = clk + 1` and never enters a read buffer. Its `arrive` keeps the default value -1, so the native fields cannot produce its latency.
- A read's `depart` is set to the issue cycle of its last command plus the read latency.
- Only the head of the pending queue can complete in a tick. A read can therefore complete after its `depart` value, and a forwarded read can wait behind an earlier read. `depart_set` and `completed` are different events.
- A write leaves its buffer when its last command issues. It has no callback, so its completion is the last command (a derived relation).

A request latency always names its endpoints, for example `arrive` to `completed`.

## Relation kinds

Every link between events, requests, resources and episodes has one kind.

| Kind | Meaning | Example |
| --- | --- | --- |
| `observed` | The backend recorded the link directly | A controller plugin's `update(request_found, req_it)` sees the request whose command is being issued |
| `derived` | A named, versioned rule computed the link | Bank state from the replay; stimulus to instance by acceptance order |
| `associated` | Temporal or statistical co-occurrence | A probe request whose lifetime overlaps an `RFMab` |

A derived link names its rule and the rule's version. An associated link names its window or statistic. A chain of links has the weakest kind among its members, with `observed` strongest and `associated` weakest.

### Mitigation association

An `RFMab` command issued at cycle c on rank r is associated with the `mitigation_target` events at cycle c in the banks of rank r. The relation kind is `derived`: the PRACLeak parser assigns each printed RFM target to the next `RFMab` record in order, one target line per addressed bank (`RFM_RULE` in `scripts/prac_events.py`), and the target takes that command's cycle. The scope is the rank, because an `RFMab` addresses every bank of its rank (`rule:prac.rfm.target_selection`). One `RFMab` is therefore linked to up to one target per bank, and a bank whose counter map is empty contributes none.

No view, label or report renders an associated link in causal wording. "Overlaps an RFM" is permitted, while "delayed by an RFM" is not.

## Observation capabilities

Each adapter declares, for every event kind, whether its observation is `complete`, `partial` or `absent`. A `partial` declaration lists the known gaps. Measures read these declarations to decide between `observed`, `inconclusive` and `not_modeled`.

Known gaps in PRACLeak (`c4809a8`):

- Forwarded reads never reach the controller plugins, so a command-side observer cannot see them. They need a hook on the `send` path.
- Refresh and mitigation commands serve internal requests, so their link to delayed requests can only be associated.
- Buffer occupancy is not exported. Queue episodes require an additional observer.
- Writes have no completion callback.

## Test obligations

- The observer's command stream equals the in-tree text recorder's stream record by record on every transparency-tested configuration.
- A fixture run with known `tCK_ps` and clock ratios reproduces hand-computed `t_ns` values.
- Same-cycle events appear in the declared tick order.
- Every event kind used by a measure has a capability declaration.
- The forwarded-read case is covered by a fixture that forces a read to match a queued write.

## Open questions

- The tick sequences of the QPRAC and Chronus controllers, read from source before their adapters are written.
- Whether a `send`-path hook for forwarded reads is worth its instrumentation cost in phase 1, or whether forwarded reads stay `not_observed` with a count.
