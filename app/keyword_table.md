# Night Watch keyword table (compiler prompt)

Every keyword a rule can use. Link each phrase of a rule to exactly one row.
`event.*` is read from the current event. `f.*` is computed from tonight's history.
Anything not in this table is missing (a leaf on it is false, except `is_missing`).

## Event fields

| Keyword | Plain meaning |
|---|---|
| event.type | The event type: SESSION_START, SESSION_END, LOGIN, DEVICE_CHANGE, SIM_SWAP, PASSWORD_RESET, BENEFICIARY_ADD, TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY, SALARY_CREDIT, REMITTANCE_IN, ANALYST_VERDICT, RULES_UPDATE. |
| event.amount | The amount in whole Taka (money events). |
| event.account_id | The customer's own account at the bank (money events). |
| event.customer.id | The customer identifier. |
| event.customer.segment | STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY or GENERAL. |
| event.customer.age_band | 18-25, 26-35, 36-45, 46-59 or 60+. |
| event.customer.account_age_days | Days since the account was opened. |
| event.customer.last_active_days | Days since the customer was last active before tonight. |
| event.customer.avg_monthly_out | The customer's average monthly outgoing amount in Taka. |
| event.customer.home_geo | The customer's usual city or district. |
| event.geo | Where this event was made (transfer, MFS cash-out, login). |
| event.device_id | The device used (transfer, login, password reset). |
| event.rail | The transfer rail: NPSB, BEFTN, RTGS or INTERNAL. |
| event.memo | Free text on a transfer or MFS cash-out; may be absent or null. |
| event.counterparty.account_id | The payee's account (transfer). |
| event.counterparty.bank | The payee's bank (transfer). |
| event.counterparty.name | The payee's name (transfer). |
| event.counterparty.first_seen | The date this customer first paid this payee, or null if never (transfer). |
| event.agent_id | The MFS agent who paid the cash out. |
| event.card_id | The card used (card payment). |
| event.merchant.id | The merchant (card payment). |
| event.merchant.category | What the merchant sells, e.g. GROCERY (card payment). |
| event.merchant.country | The merchant's country, e.g. BD (card payment). |
| event.entry_mode | How the card was used: ONLINE or POS. |
| event.biller_category | What kind of bill, e.g. ELECTRICITY. |
| event.source | Who paid the salary. |
| event.source_country | Where the incoming remittance came from. |
| event.success | Whether the login worked. |
| event.old_device_id | The device before a device change. |
| event.new_device_id | The device after a device change. |
| event.method | How the password was reset, e.g. SMS_OTP or CALL_CENTER. |
| event.beneficiary.account_id | The account saved as a payee. |
| event.beneficiary.bank | The saved payee's bank. |
| event.beneficiary.name | The saved payee's name. |
| event.ref_seq | The seq of the earlier event an analyst verdict is about. |
| event.verdict | FRAUD or LEGIT (analyst verdict). |

## Built-in facts

| Keyword | Plain meaning |
|---|---|
| account.balance | What the customer could still spend from account_id just before this event. Money-out events only. |
| txn.hour | The hour a Dhaka clock showed when the event happened, 0-23. Money-out events only. |
| txn.geo_is_home | Whether geo is exactly customer.home_geo. Money-out events that carry a geo; missing otherwise. |
| txn.amount_pct_of_monthly_avg | floor(amount x 100 / max(1, avg_monthly_out)). Money-out events only. |
| counterparty.is_new | Whether this is a transfer to a payee this customer has never paid before: first_seen is null. Transfers only. |
| counterparty.first_seen_days | How many days ago, on a Dhaka calendar, the customer first paid this payee. Missing if first_seen is null. Transfers only. |
| counterparty.confirmed_fraud | Whether the bank's analysts have confirmed this payee as a fraudster. False if never. Transfers only. |
| counterparty.mins_since_beneficiary_add | Whole minutes since this customer last added this payee as a beneficiary (beneficiary.account_id equals counterparty.account_id). Missing if never. Transfers only. |

## Features

A feature's window is inclusive at both ends. "The current event also counts" means
the current event is included if it qualifies. "The current event does not count"
means only earlier history events count. Empty value is shown.

| Keyword | Plain meaning |
|---|---|
| f.agents_90m | Number of different agent_id values among the MFS cash-outs of the same account in the 90 minutes before this event; current counts. 0 if none. |
| f.bills_20m | Number of bill payments of the same account in the 20 minutes before this event; current does not count. 0 if none. |
| f.card_30m | Number of card payments of the same card in the 30 minutes before this event; current does not count. 0 if none. |
| f.card_txn_15m | Number of card payments of the same card in the 15 minutes before this event; current does not count. 0 if none. |
| f.card_count_10m | Number of card payments of the same card in the 10 minutes before this event; current does not count. 0 if none. |
| f.card_cnt_5m | Number of card payments of the same card in the 5 minutes before this event; current does not count. 0 if none. |
| f.card_max_120m | Largest amount among the card payments of the same card in the 120 minutes before this event; current counts. Missing if none. |
| f.card_max_30m | Largest amount among the card payments of the same card in the 30 minutes before this event; current does not count. Missing if none. |
| f.cash_count_60m | Number of MFS cash-outs of the same customer in the 60 minutes before this event; current does not count. 0 if none. |
| f.cash_max_45m | Largest amount among the MFS cash-outs of the same account in the 45 minutes before this event; current does not count. Missing if none. |
| f.cashouts_10m | Number of MFS cash-outs of the same account in the 10 minutes before this event; current does not count. 0 if none. |
| f.cp_senders_30m | Number of different account_id values among the transfers to the same payee account in the 30 minutes before this event; current counts. 0 if none. |
| f.senders_15m | Number of different account_id values among the transfers to the same payee account in the 15 minutes before this event; current counts. 0 if none. |
| f.senders_to_cp_60m | Number of different account_id values among the transfers to the same payee account in the 60 minutes before this event; current counts. 0 if none. |
| f.payers_60m | Number of different account_id values among the transfers to the same payee account in the 60 minutes before this event; current does not count. 0 if none. |
| f.cust_amt_60m | Sum of amount over the transfers or logins of the same customer in the 60 minutes before this event; events without amount are skipped; current does not count. 0 if none. |
| f.dev_big_60m | Number of transfers or MFS cash-outs of the same device with amount at least 10000 in the 60 minutes before this event; current does not count. 0 if none. |
| f.dev_fail_30m | Number of failed logins of the same device in the 30 minutes before this event; current does not count. 0 if none. |
| f.dev_people_60m | Number of different customer_id values among the logins or transfers of the same device in the 60 minutes before this event; current does not count. 0 if none. |
| f.devices_60m | Number of different device_id values among the logins of the same customer in the 60 minutes before this event; current does not count. 0 if none. |
| f.failed_25m | Number of failed logins of the same customer in the 25 minutes before this event; current does not count. 0 if none. |
| f.failed_logins_20m | Number of failed logins of the same customer in the 20 minutes before this event; current does not count. 0 if none. |
| f.failed_logins_30m | Number of failed logins of the same customer in the 30 minutes before this event; current does not count. 0 if none. |
| f.failed_logins_45m | Number of failed logins of the same customer in the 45 minutes before this event; current does not count. 0 if none. |
| f.failed_logins_60m | Number of failed logins of the same customer in the 60 minutes before this event; current does not count. 0 if none. |
| f.out_count_10m | Number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 10 minutes before this one; current does not count. 0 if none. |
| f.out_count_15m | Same, 15 minutes. |
| f.out_count_20m | Same, 20 minutes. |
| f.out_count_25m | Same, 25 minutes. |
| f.out_count_30m | Same, 30 minutes. |
| f.out_cnt_60m | Same, 60 minutes. |
| f.out_sum_15m | Sum of amount over the outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 15 minutes before this event; current does not count. 0 if none. |
| f.out_sum_30m | Same, 30 minutes. |
| f.out_sum_60m | Same, 60 minutes. |
| f.out_sum_90m | Same, 90 minutes. |
| f.out_sum_30m_inc | Same as f.out_sum_30m but the current event also counts if it qualifies ("including this one"). |
| f.out_new_sum_90m | Sum of amount over the transfers from the same account to a payee with first_seen missing or null in the 90 minutes before this event; current does not count. 0 if none. |
| f.small_card_10m | Number of card payments of the same card with amount at most 100 in the 10 minutes before this event; current does not count. 0 if none. |
| f.tr_max_60m | Largest amount among the transfers from the same account in the 60 minutes before this event; current does not count. Missing if none. |
| f.last_memo | The memo of the latest earlier transfer of the same account. Missing if none or if that memo is absent/null. |
| f.last_out_memo | The memo of the latest earlier transfer or MFS cash-out of the same account. Missing if none or if that memo is absent/null. |
| f.last_reset_method | The method of the latest earlier password reset of the same customer. Missing if none. |
| f.new_device | The new_device_id of the latest earlier device change of the same customer. Missing if none. |
| f.mins_since_device_change | Whole minutes since the latest earlier device change of the same customer. Missing if none. |
| f.mins_since_sim_swap | Whole minutes since the latest earlier SIM swap of the same customer. Missing if none. |
| f.mins_since_reset | Whole minutes since the latest earlier password reset of the same customer. Missing if none. |
| f.mins_since_fail | Whole minutes since the latest earlier failed login of the same customer. Missing if none. |
| f.mins_since_login | Whole minutes since the latest earlier successful login of the same customer. Missing if none. |
| f.mins_since_out | Whole minutes since the latest earlier outgoing payment (transfer, MFS cash-out, card payment or bill payment) of the same account. Missing if none. |

## Outcome words

| Decision | Words |
|---|---|
| APPROVE | approve it |
| HOLD | hold it (for the analysts) |
| DECLINE | decline it |

| Reason | Words |
|---|---|
| ACCOUNT_TAKEOVER | as an account takeover |
| MULE_ACTIVITY | as mule activity |
| SOCIAL_ENGINEERING_SCAM | as a social engineering scam |
| CARD_TESTING | as card testing |
| DORMANT_REACTIVATION | as a dormant reactivation |
| NONE | with no fraud reason |

- Freeze: "and freeze the account" -> `freeze: true`; otherwise false. Only meaningful on DECLINE.
- Stop: "and don't check any further rules" -> `stop: true`; "and keep checking the rest" -> `stop: false`.

## Condition language

```
condition = {"fact": keyword, "op": operator, "value": value}
          | {"all": [condition, ...]}      # empty all is true
          | {"any": [condition, ...]}      # empty any is false
          | {"not": condition}
```

Operators: `eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`,
`contains_any`, `is_missing`.

- `eq`/`neq`: same JSON type, strings case-sensitive exact. Booleans are not numbers.
- `gt`/`gte`/`lt`/`lte`: fact must be a number, not a boolean.
- `in`/`not_in`: value is an array. An element of a different type never equals the
  fact. Empty array: `in` false, `not_in` true.
- `contains_any`: fact must be a string; value is an array of strings; NFC-normalize
  and lower-case both sides; substring; empty array false; an empty-string element
  matches any present string.
- `is_missing`: fact is missing or null.
- Missing/null fact or type mismatch: the leaf is FALSE for every operator except
  `is_missing`, including `neq` and `not_in`. `not` over it becomes true.

## Desk conventions

- "X or more" / "at least X" -> `gte`. "X or less" / "no more than X" -> `lte`.
  "more than X" -> `gt`. "less than X" -> `lt`.
- "is not equal to" / "is something other than" -> `neq`.
- "is one of" -> `in`; "is none of" -> `not_in` (also for one element).
- "contains any of these, ignoring case: ..." -> `contains_any`.
- "is missing or null" -> `is_missing`.
- "it is not the case that ..." -> `{"not": ...}` over the whole following group.
- "both A and B" / "all of these" / "three things come together: A, B, C" -> `all`.
- "either A or B" / "any one of these" -> `any`.
- Empty list/group: "one of an empty list of values, which is never true" -> `in`
  with `[]`; "all of an empty list of conditions are met" -> `all` with `[]`.
- Numbers are literal digits, possibly negative or large. Quoted strings keep exact
  case, spacing and Bangla. Booleans are true/false; null is null. When the type is
  named: "the number 1" -> 1; "the string \"7000\"" -> "7000".
- Enum phrases: "sent by RTGS" -> event.rail eq "RTGS"; "elderly customers" ->
  event.customer.segment eq "ELDERLY"; "aged 60 or more" -> event.customer.age_band
  eq "60+"; entry modes ONLINE/POS; verdicts FRAUD/LEGIT.
- The outcome may come first or last. The condition is everything else. Add nothing
  the text does not say.

## Worked examples

Rule text:
"Decline it as an account takeover and freeze the account when three things come together: the customer's latest SIM swap was 60 minutes ago or less, it's a transfer to a payee this customer has never paid before, and either the amount is at least 50000 Taka or this account already made at least 1 outgoing payment (a transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before this one. Once that matches, don't check any further rules."

Compiled:
```json
{"when":{"all":[{"fact":"f.mins_since_sim_swap","op":"lte","value":60},{"fact":"counterparty.is_new","op":"eq","value":true},{"any":[{"fact":"event.amount","op":"gte","value":50000},{"fact":"f.out_count_10m","op":"gte","value":1}]}]},"then":{"decision":"DECLINE","reason":"ACCOUNT_TAKEOVER","freeze":true},"stop":true}
```

Rule text:
"If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."

Compiled:
```json
{"when":{"all":[{"fact":"f.failed_logins_45m","op":"gte","value":2},{"fact":"f.mins_since_sim_swap","op":"lte","value":60}]},"then":{"decision":"HOLD","reason":"ACCOUNT_TAKEOVER","freeze":false},"stop":false}
```

Rule text:
"If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."

Compiled:
```json
{"when":{"all":[{"fact":"f.mins_since_sim_swap","op":"lte","value":60},{"fact":"counterparty.is_new","op":"eq","value":true},{"any":[{"fact":"event.amount","op":"gte","value":50000},{"fact":"f.out_count_10m","op":"gte","value":1}]}]},"then":{"decision":"DECLINE","reason":"ACCOUNT_TAKEOVER","freeze":true},"stop":true}
```
