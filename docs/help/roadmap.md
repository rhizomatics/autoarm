---
icon: material/road-variant
description: Future plans and ideas for AutoArm
---
# Roadmap

See [RFCs](../developer/rfcs/index.md)

## Minor

- Translations for Assist answers, along with the sentences they answer, which are English only
- offer 'dusk' as alternative to sunset

### Next change in notifications

Notifications say when the alarm is next expected to change if a calendar event, Times of the Day sensor or Schedule is live, see [Next Change](../configuration/notifications.md#next-change). These are the cases not covered yet, and what was found out about each.

| Next change | Feasible? | Findings |
|---|---|---|
| Sunrise or sunset, such as *disarmed until sunset* | Yes | Times are known, and kept within the earliest and latest times. Whether each trigger is active depends on calendar events that day. Sunrise and sunset are ignored for one to two hours after a change by hand, as interventions are only cleared out on the hour |
| A bedtime or other period starting, such as *disarmed until bedtime* | Yes | The start is already worked out, to check nothing comes before the end of a live period. Needs putting in order with sunrise and sunset, to give the first that changes the state |
| A calendar event starting | Mostly | Events are only tracked shortly before they start, so the calendar has to be read further ahead, and an event can be added or moved after the notification. Occupancy can override recurring events |
| End of an event with other periods or events in between, such as a week's vacation with a nightly bedtime | Yes, with more work | Needs to know which sensors will be on at a future time, not only their next change. A Schedule's whole week can be read, a Times of the Day sensor gives only its next change |
| End of an event in the dark, with a bedtime sensor | Yes, with more work | Depends on whether bedtime has ended since sunset, which is only worked out for now, not a future time |
| Last day of an away or vacation event | No | Someone coming home ends it early, unless that's turned off in the options, when the end is already given |
| Armed away with everyone out | No | Ends when someone comes home |
| Transition conditions in YAML | No | Can depend on any entity, or on the time. The end of a period is still given where its end mode is a fixed state, occupancy or manual, as these don't use the conditions |

The first two together would give the other half of the idea, a disarmed notification that says when it will next be armed. They rely on more staying the same than the end of a period does, so are more likely to be wrong.
