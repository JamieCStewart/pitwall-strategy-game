# Clean table columns

Generated from `src/f1game/ingest/schema.py`.

## races

One row per race.

| Column | Type | Meaning |
|---|---|---|
| `session_key` | Int64 | OpenF1 key of the race |
| `meeting_key` | Int64 | OpenF1 key of the race weekend |
| `year` | Int64 | Season |
| `meeting_name` | String | Name of the Grand Prix |
| `circuit` | String | Circuit short name |
| `circuit_key` | Int64 | OpenF1 key of the circuit |
| `started_at` | Datetime(time_unit='us', time_zone='UTC') | Race start, from race control |
| `finished_at` | Datetime(time_unit='us', time_zone='UTC') | Chequered flag, from race control |
| `laps` | Int64 | Laps completed by the winner |
| `wet_race` | Boolean | Any driver used intermediate or wet tyres |
| `rain_reported` | Boolean | Any weather sample during the race reported rain |
| `track_temp_c` | Float64 | Median track temperature during the race |
| `air_temp_c` | Float64 | Median air temperature during the race |

## laps

One row per car per lap. Excluded laps are kept, with the reasons.

| Column | Type | Meaning |
|---|---|---|
| `session_key` | Int64 | OpenF1 key of the race |
| `driver_number` | Int64 | Car number |
| `lap` | Int64 | Lap number, from 1 |
| `started_at` | Datetime(time_unit='us', time_zone='UTC') | Approximate start of the lap |
| `lap_time_s` | Float64 | Lap time; null when OpenF1 has none |
| `sector_1_s` | Float64 | Sector 1 time |
| `sector_2_s` | Float64 | Sector 2 time |
| `sector_3_s` | Float64 | Sector 3 time |
| `stint` | Int64 | Stint number, from 1 |
| `compound` | String | Tyre label. Not comparable between tracks |
| `tyre_age` | Int64 | Laps already on the tyres when the lap began |
| `position` | Int64 | Race position at the end of the lap |
| `track_status` | List(String) | Non-green statuses during the lap |
| `gap_ahead_s` | Float64 | Median gap to the car one place ahead; null for leader |
| `line_gap_s` | Float64 | Time since any car, lapped or not, last crossed the line, at the lap's start |
| `clean_air` | Boolean | Both gaps are over the config threshold; null when a gap is unknown |
| `exclusions` | List(String) | Why the lap is unusable for fitting |
| `usable` | Boolean | No exclusions: a clean lap as defined in SPEC 4.4 |

## stints

One row per car per set of tyres.

| Column | Type | Meaning |
|---|---|---|
| `session_key` | Int64 | OpenF1 key of the race |
| `driver_number` | Int64 | Car number |
| `stint` | Int64 | Stint number, from 1 |
| `compound` | String | Tyre label |
| `lap_start` | Int64 | First lap of the stint |
| `lap_end` | Int64 | Last lap of the stint |
| `tyre_age_at_start` | Int64 | Laps already on the tyres when fitted |

## pit_stops

One row per trip through the pit lane.

| Column | Type | Meaning |
|---|---|---|
| `session_key` | Int64 | OpenF1 key of the race |
| `driver_number` | Int64 | Car number |
| `lap` | Int64 | The in-lap |
| `exited_at` | Datetime(time_unit='us', time_zone='UTC') | Approximate time of leaving the pit lane |
| `lane_s` | Float64 | Time in the pit lane |
| `stationary_s` | Float64 | Time stopped; exists from the 2024 US Grand Prix |
| `track_status` | List(String) | Non-green statuses at that moment |
| `pending_penalty_s` | Float64 | Time penalties announced since the car's last stop, probably served at this one |

## results

One row per car.

| Column | Type | Meaning |
|---|---|---|
| `session_key` | Int64 | OpenF1 key of the race |
| `driver_number` | Int64 | Car number |
| `driver` | String | Three-letter code |
| `team` | String | Team name in that race |
| `grid` | Int64 | Qualifying grid, which can miss later changes |
| `start_position` | Int64 | Last position reported before the start |
| `finish` | Int64 | Classified position; null if not classified |
| `laps` | Int64 | Laps completed |
| `dnf` | Boolean | Retired |
| `dns` | Boolean | Did not start |
| `dsq` | Boolean | Disqualified |
| `total_time_s` | Float64 | Race time with penalties; null unless on the lead lap |

## track_status

One row per non-green period.

| Column | Type | Meaning |
|---|---|---|
| `session_key` | Int64 | OpenF1 key of the race |
| `status` | String | safety_car, vsc, red_flag or yellow |
| `sector` | Int64 | Marshalling sector for a yellow; null for the whole track |
| `started_at` | Datetime(time_unit='us', time_zone='UTC') | Start |
| `ended_at` | Datetime(time_unit='us', time_zone='UTC') | End, when the track was declared clear |
