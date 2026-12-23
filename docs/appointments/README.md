# Appointment UI screenshots

These screenshots were captured with the opt-in in-memory auth and appointment fixtures (`VITE_AUTH_MOCK=true`, `VITE_APPOINTMENTS_MOCK=true`). They use synthetic people and dates and document the responsive booking and cabinet interfaces. They are not evidence of a real API or server-role acceptance run.

| Screen | Desktop | Mobile |
| --- | --- | --- |
| Parishioner booking | [booking-desktop.png](booking-desktop.png) | [booking-mobile.png](booking-mobile.png) |
| Parishioner appointments | [parishioner-cabinet-desktop.png](parishioner-cabinet-desktop.png) | [parishioner-cabinet-mobile.png](parishioner-cabinet-mobile.png) |
| Priest schedule and requests | [priest-cabinet-desktop.png](priest-cabinet-desktop.png) | [priest-cabinet-mobile.png](priest-cabinet-mobile.png) |

The PostgreSQL 16 acceptance run used two browser contexts (desktop priest and mobile parishioner).
The priest opened a slot and approved the booking. The parishioner saw the status after a reload.
Two parallel requests from different parishioners returned 201 and 409 SLOT_TAKEN.
After rejection, concurrent identical retries returned the same appointment ID.
