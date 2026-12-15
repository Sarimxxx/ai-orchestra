# bank

A toy event-sourced bank. Every change is an event in an append-only `EventStore`;
balances are a projection of those events.

## Events

Events get a sequence number `seq` when they are appended: 1, 2, 3, … The projection
applies them in that order. `Opened`, `Deposited`, `Withdrawn`, `Transferred` and `Closed`
are the only events.

## Rules

* Amounts are positive whole numbers.
* An account cannot go below zero and a closed account accepts nothing.
* `AccountView.recent` lists the last five amounts that moved through the account,
  newest last (withdrawals and outgoing transfers negative).

## Snapshots

`Bank(snapshot_every=N)` saves a snapshot after every N-th event. A snapshot taken at
sequence number N reflects exactly events 1..N, and it never changes afterwards, whatever
happens to the bank later.

`Bank.restore(events, snapshots)` starts from the latest snapshot and applies the events
whose `seq` is greater than the snapshot's. The result must equal a full replay of all
events: same accounts, balances, `recent` lists and next sequence number. Without any
snapshot, restoring replays every event.
