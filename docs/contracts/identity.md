# Identity

Version: 0.1 (draft)

DRAMdpnd uses three identifiers at three semantic levels. The stimulus ID names an input shared by several runs. The request instance ID names one logical request inside one run. The event ID names one recorded event inside one run. Only the stimulus ID crosses runs.

## Stimulus ID

A stimulus ID identifies an element of the workload before it reaches the memory system. It is derived from the workload and the frontend's semantics, never from timing. Two runs can share a stimulus ID only when they consumed the same workload.

| Frontend class | Components | Status |
| --- | --- | --- |
| Open-loop trace | `trace_sha256`, `index`, `pass` | `LoadStoreTrace` verified, `ReadWriteTrace` verified with drops |
| Closed-loop processor | `core_id`, `op_seq` | Provisional, decided in M1 |

`index` is the zero-based record position in the trace file. `pass` counts how many times the frontend has wrapped around the trace. `op_seq` is the position of a memory operation in one core's instruction stream. Its exact definition depends on how BHO3 and SimpleO3 create memory operations, which has not been read from source yet.

### Verified frontend semantics

`LoadStoreTrace` in upstream Ramulator 2.0 (`f99b877`) and in PRACLeak (`c4809a8`) sends the current record and advances only when `send` returns true. A rejected record is retried on the next frontend tick, so order is preserved and every stimulus reaches the memory system exactly once per pass. Acceptance times depend on backpressure.

`ReadWriteTrace` in the same two revisions ignores the return value of `send` and advances on every tick. A rejected record is dropped and never retried. Each stimulus therefore maps to zero or one request instance. A dropped stimulus is an observable event, and two runs that drop different stimuli do not consume the same workload.

### Cardinality

The mapping from stimulus to request instance is a declared property of the frontend, not an assumption. Each adapter declares it per frontend after reading the source:

| Mapping | Meaning | Example |
| --- | --- | --- |
| `one_to_one` | Every stimulus becomes exactly one instance | `LoadStoreTrace` |
| `zero_or_one` | A stimulus can be dropped | `ReadWriteTrace` |
| `many_to_one` | Several stimuli merge into one instance | MSHR merging in a closed-loop frontend |
| `none_to_one` | An instance has no stimulus | LLC writeback |
| `undeclared` | Not yet verified | Any frontend before review |

Alignment across runs through an `undeclared` frontend carries the label `approximate`. A closed-loop frontend may combine several mappings, and the adapter declares each one it produces.

## Request instance ID

A request instance ID identifies one logical request from its acceptance by the memory system until its completion or the end of the run.

Representation: unsigned 64-bit integer. Zero means no instance. The first accepted request of a run receives 1.

### Lifecycle rules

1. The ID is assigned at acceptance. A rejected `send` consumes no ID.
2. Every copy of a request keeps its ID. Controller buffers, the active buffer and the pending queue hold copies of the `Request` object, and the ID travels with them.
3. A new logical request receives a new ID, even when it is caused by another request. An LLC writeback is an example.
4. A request that enters the controller without passing through the memory system's `send` is internal. It carries ID 0 and the flag `internal`, and it is identified by the events it produces. In PRACLeak, the `PREA` and `RFMab` requests queued for ABO recovery and the `VRR` requests sent by mitigation plugins through `priority_send` are internal.
5. No scheduling, arbitration, timing or mitigation decision reads the ID.
6. The ID is unique within one run and is not compared across runs.

### Where the ID is assigned

`IMemorySystem::send` takes its `Request` by value in Ramulator 2.0 (`f99b877`) and in PRACLeak (`c4809a8`). The caller therefore cannot read an ID written by the memory system. The ID is written into the memory system's copy before it is dispatched to the controller, since the controller's `send` copies the request into a buffer. The run's counter advances only if the controller accepts.

The stimulus and instance are linked by acceptance order. If the frontend is the only caller of the memory system's `send`, its k-th accepted send is instance k. This link is derived, and it is exact only under that precondition, which is verified per tree. In PRACLeak the callers are the trace frontends, the two LLC implementations and the gem5 wrapper. Mitigation plugins use the controller's `priority_send` instead.

### Carrier

The ID is carried in a new `instance_id` field of `Request`. This requires a source change in each artifact tree, which is permitted only under the [Controlled Instrumentation Exception](instrumentation.md).

| Alternative | Decision | Reason |
| --- | --- | --- |
| Reuse `scratchpad` | Rejected | The PRAC and BLISS schedulers in the PRACLeak and QPRAC trees write it |
| Use the object address | Rejected | Requests are copied between buffers |
| Derive from source, address, `arrive` and type | Legacy evidence only | Collisions are possible; colliding records are marked `ambiguous` |
| Add `instance_id` to `Request` | Accepted under the exception | Requires the three-profile transparency test |
| Redesign the simulator | Rejected | The original artifact remains the authoritative execution target |

If a backend's native trace already identifies requests, no instrumentation is added for it.

## Event ID

An event ID is the pair `(source, seq)`. `source` names the stream that recorded the event, such as `command`, `request` or `mechanism`. `seq` is a zero-based counter within that stream and run. Event IDs order events within one stream only. Ordering across streams uses time and the adapter's intra-cycle rule (see [behavior model](behavior-model.md)).

## Invariants

- Every accepted request has exactly one nonzero instance ID, and no two accepted requests in a run share one.
- Every command event that serves a non-internal request names that request's instance ID.
- Every instance ID that appears in a command event also appears in an acceptance event.
- The acceptance sequence observed at the frontend and the sequence of assigned instance IDs have the same length.

## Test obligations

- Unit tests for each frontend adapter against hand-written traces with forced rejections: retries for `LoadStoreTrace`, drops for `ReadWriteTrace`.
- A check that no source file in the instrumented tree reads `instance_id` outside the identity patch.
- The four invariants above, checked on every recorded run that claims instance identity.
- The three-profile transparency test for the patch.

## Open questions

- The definition of `op_seq` for BHO3 and SimpleO3, and the cardinality of their LLC and MSHR mapping. Open until M1, where it is decided from the source.
- Whether QPRAC's and Chronus's trees have additional callers of the memory system's `send`.
- Whether `pass` should restart workload equivalence checks at each wrap, or whether runs that end mid-pass compare only their common prefix.
