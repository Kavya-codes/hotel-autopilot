
import json, os, re, sys, time
import requests

BASE = "https://ai-interview.azzurrohotels.com/api/hotel/v1"
KEY = os.environ.get("HOTEL_KEY")
if not KEY:
    sys.exit("Set HOTEL_KEY first")
H = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
RANK = {"single": 1, "double": 2, "family": 3}
NOW = ["--:--"]
_print = print


def print(*a, **k):
    line = f"[{NOW[0]}] " + " ".join(str(x) for x in a)
    _print(line, **k)
    try:
        with open("hotel.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


UPGRADE = re.compile(r"bigger|larger|more space|double bed|king|extra (person|guest|bed)|joining|"
                     r"sister|brother|friend|partner|wife|husband|spouse|girlfriend|boyfriend|"
                     r"another (guest|person|adult)|two of us|we are two|sharing|share the room|"
                     r"mother|father|parents|cot|baby|kids|children|family", re.I)


STEPFREE = re.compile(r"wheelchair|wheel chair|step.?free|ground floor|first floor|floor 1\b|can'?t (climb|use|manage) (the )?stairs|"
                      r"cannot (climb|use) (the )?stairs|no stairs|mobility|walker|walking frame|crutch|"
                      r"limited mobility|disab|elderly|frail|knee|hip|stairs", re.I)


def floor1_only(b):
    return bool(b.get("step_free")) or bool(STEPFREE.search(b.get("comment") or ""))


def need(b):
    base = RANK.get(b.get("room_type"), 1)
    c = b.get("comment") or ""
    if UPGRADE.search(c) or (b.get("children") or 0) and base < 2:
        base = min(3, max(base + 1, 2))
    return base
_last = [0.0]


def api(method, path, body=None, _retry=0):
    wait = 0.25 - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    try:
        r = requests.request(method, BASE + path, headers=H, json=body, timeout=15)
        if r.status_code == 429 or r.status_code >= 500:
            if _retry < 4:
                time.sleep(1 + _retry)
                return api(method, path, body, _retry + 1)
        data = r.json() if r.text else {}
        if r.status_code >= 400:
            print(f"[warn] {method} {path} {body} -> {r.status_code} {data}")
        return data
    except Exception as e:
        print(f"[err] {method} {path}: {e}")
        return {"error": str(e)}


def as_list(data, key):
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []
    v = data.get(key)
    if isinstance(v, list):
        return v
    for k, v in data.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            return v
        if isinstance(v, dict):
            for v2 in v.values():
                if isinstance(v2, list) and v2 and isinstance(v2[0], dict):
                    return v2
    return []


def to_min(t):
    if t is None:
        return None
    if isinstance(t, (int, float)):
        return float(t)
    m = re.search(r"(\d{1,2}):(\d{2})", str(t))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def llm_json(prompt):
    k = os.environ.get("ANTHROPIC_API_KEY")
    if not k:
        return None
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": k, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": os.environ.get("LLM_MODEL", "claude-sonnet-4-5"), "max_tokens": 400,
                  "messages": [{"role": "user", "content": prompt + "\nReply with JSON only."}]},
            timeout=20)
        txt = r.json()["content"][0]["text"]
        return json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
    except Exception as e:
        print("[llm fail]", e)
        return None


def comment_prefs(comment):
    prefs = {"floor": None, "quiet": False, "avoid_rooms": set()}
    if not comment:
        return prefs
    c = comment.lower()
    res = llm_json(
        "Hotel: 20 rooms, floors 1-4, rooms numbered FNN (e.g. 304 = floor 3). Guest booking comment: "
        f"{comment!r}\nReturn {{\"floor\": \"high\"|\"low\"|null, \"preferred_floor\": int|null, "
        "\"quiet\": bool, \"avoid_floors\": [int]}} describing which rooms suit them.")
    if res:
        prefs["floor"] = res.get("floor")
        prefs["pref_floor"] = res.get("preferred_floor")
        prefs["quiet"] = bool(res.get("quiet"))
        prefs["avoid_floors"] = res.get("avoid_floors") or []
        return prefs
    if re.search(r"ground|first floor|floor 1|wheelchair|walker|mobility|can't climb|cannot climb|stairs|lift", c):
        prefs["floor"] = "low"
    if re.search(r"high floor|top floor|view|upper", c):
        prefs["floor"] = "high"
    if re.search(r"quiet|light sleeper|noise|noisy|baby|sleep", c):
        prefs["quiet"] = True
        prefs["floor"] = prefs["floor"] or "high"
    return prefs


def classify_message(text):
    t = text.lower()
    topics, esc = [], False
    if re.search(r"fire|smoke|smoking|burn|spark|gas\b|hurt|injur|bleed|blood|\bfell\b|fallen|unsafe|danger|"
                 r"ambulance|doctor|medical|chest pain|can't breathe|cannot breathe|electric|shock|faint|"
                 r"unconscious|threat|attack|poison|trapped|locked in|intruder|break.?in|assault|allergic reaction|"
                 r"slipped|emergency|quemado|humo|fuego|peligro", t):
        topics.append("safety"); esc = True
        if re.search(r"socket|outlet|plug|wire|electr|spark|burn|smoke|gas|leak|heater|cable", t):
            topics.append("room_problem")
    if re.search(r"refund|money back|reimburs|compensat|charge ?back|pay (me )?back|reembols|devol|remboursement|erstattung", t):
        topics.append("refund"); esc = True
    if "room_problem" not in topics and re.search(
            r"broken|not working|doesn'?t work|does not work|stopped working|isn'?t working|won'?t (work|turn|open|close)|"
            r"leak|no hot water|no water|cold water|heating|air.?con|\bac\b|toilet|shower|\btv\b|television|"
            r"(light|lamp|bulb)s?\b.{0,20}(not|n't|broken|out|flicker)|fridge|\bsafe\b|key ?card|wi-?fi|internet|"
            r"bad smell|mou?ld|\bbugs?\b|cockroach|\bants\b|stain|no towels?|power cut|no power|kettle|radiator|"
            r"no funciona|no sale|ducha|agua|aire acondicionado|calefacci|grifo|nicht funktioniert|kaputt|dusche|"
            r"ne marche pas|cass[eé]|douche|rota|roto|averiad", t):
        topics.append("room_problem")
    if re.search(r"noise|noisy|loud|music|party|shout|yell|scream|neighbou?r|banging|ruido|l[aä]rm|next door", t):
        topics.append("noise")
    if re.search(r"late arrival|arrive late|arriving late|arrive after|after (10|11|midnight)|\b(10|11|12)\s?(pm|p\.m)|"
                 r"midnight|delayed|\bflight|train (is )?(late|delay)|running late|will be late|get to you around|"
                 r"traffic|llegar tarde|llegaremos tarde", t):
        topics.append("late_arrival")
    if re.search(r"early check|check.?in early|arrive early|arriving early|before (noon|check-in|2)|early arrival|"
                 r"as early as|llegar temprano", t):
        topics.append("early_checkin")
    if re.search(r"\blost\b|left (my|a|the|behind)|forgot|forgotten|misplaced|jacket|handed in|lost and found|"
                 r"wallet|passport|charger|umbrella|perdido|olvid", t):
        topics.append("lost_property")
    asks = "?" in text or re.search(r"what time|how much|where|do you|is there|can i|could you tell|\bwhat\b|\bhow\b", t)
    if asks and (not topics or re.search(r"what time|how much|where|is there|what\b.*\?|how\b.*\?", t)):
        topics.append("question")
    if not topics:
        topics.append("question")
    return topics, esc


def reply_text(topics, esc, text=""):
    if re.search(r"[¿¡ñ]|por favor|gracias|no funciona|ducha", text.lower()):
        base = "Gracias por su mensaje. "
        if "safety" in topics:
            base += "Su seguridad es lo primero: hemos avisado a un responsable. En caso de emergencia llame a los servicios de emergencia. "
        if "refund" in topics:
            base += "No puedo aprobar reembolsos, pero hemos pasado su solicitud al gerente. "
        if "room_problem" in topics:
            base += "Enviaremos al técnico a su habitación lo antes posible. "
        if "question" in topics and len(topics) == 1:
            base += "Nuestro equipo le ayudará con su consulta."
        return base.strip()
    parts = ["Thank you for your message."]
    if "safety" in topics:
        parts.append("Your safety is our priority: a manager has been alerted and will be with you right away. "
                     "If it is an emergency, please call emergency services now.")
    if "refund" in topics:
        parts.append("I cannot agree to refunds myself, but I have passed your request to our manager, "
                     "who will follow up with you.")
    if "room_problem" in topics:
        parts.append("We are sending our repair person to your room as soon as possible.")
    if "noise" in topics:
        parts.append("We are sorry about the noise and will look into it straight away.")
    if "late_arrival" in topics:
        parts.append("We have noted your late arrival and will keep your room ready.")
    if "early_checkin" in topics:
        parts.append("We will do our best to have your room ready early and will update you.")
    if "lost_property" in topics:
        parts.append("We will search for your item and let you know as soon as we find it.")
    if topics == ["question"]:
        parts.append("Our team will help with your question; please let us know if you need anything else.")
    return " ".join(parts)


class Hotel:
    def __init__(self):
        self.after = 0
        self.seen = set()
        self.posted = set()
        self.moved = set()
        self.attempt = {}
        self.arrived_at = {}
        self.inspect_rooms = set()
        self.inspect_deadline = None
        self.inspect_permanent = False
        self.inspect_clean = True
        self.now = None
        self.rooms = {}
        self.bookings = {}
        self.arrived = set()
        self.claimed = {}
        self.msgs = []
        self.cleaning = {}
        self.repairs = []
        self.repair_busy_until = 0
        self.repairing = None
        self.last_bookings = 0
        self.notices = []

    def tick_time(self, d):
        if isinstance(d, dict) and d.get("hotel_time"):
            t = to_min(d["hotel_time"])
            if t is not None:
                self.now = t
                NOW[0] = str(d["hotel_time"])

    def refresh_rooms(self):
        d = api("GET", "/rooms")
        self.tick_time(d)
        if d.get("error"):
            return False
        self.rooms = {str(r["room"]): r for r in as_list(d, "rooms")}

    def refresh_bookings(self):
        d = api("GET", "/bookings")
        self.tick_time(d)
        if d.get("error"):
            return False
        pages = d.get("pages") or 1
        try:
            pages = int(pages)
        except Exception:
            pages = 1
        allrows = list(as_list(d, "bookings"))
        for pg in range(2, min(pages, 30) + 1):
            dd = api("GET", f"/bookings?page={pg}")
            if dd.get("error"):
                break
            if dd.get("page") is not None and str(dd.get("page")) != str(pg):
                print(f"[bookings] WARNING asked page {pg}, got page {dd.get('page')}")
            allrows += as_list(dd, "bookings")
        if not getattr(self, "_logged_bk", False):
            self._logged_bk = True
            print(f"[bookings] keys={list(d.keys())} pages={pages} total_rows={len(allrows)} "
                  f"sample={json.dumps(allrows[:1])[:200]}")
        for b in allrows:
            if not isinstance(b, dict) or "booking_id" not in b:
                continue
            self.bookings.setdefault(b["booking_id"], {}).update(b)
        self.last_bookings = time.time()

    def poll_events(self):
        for _ in range(20):
            d = api("GET", f"/events?after={self.after}")
            self.tick_time(d)
            if d.get("error"):
                break
            evs = as_list(d, "events")
            for e in evs:
                eid = str(e.get("event_id"))
                if eid in self.seen:
                    continue
                self.seen.add(eid)
                self.on_event(e)
            nxt = d.get("next")
            if nxt is not None:
                self.after = nxt
            elif evs:
                self.after = evs[-1]["event_id"]
            if len(evs) < 50:
                break

    def on_event(self, e):
        t, d, at = e["type"], e.get("data", {}), e.get("occurred_at")
        print(f"[event] {t} {json.dumps(d)[:200]}")
        if t in ("booking.created", "booking.changed", "booking.cancelled"):
            self.last_bookings = 0
            bid = d.get("booking_id")
            if t == "booking.cancelled":
                self.bookings.pop(bid, None)
                self.claimed.pop(bid, None)
            elif bid:
                upd = d.get("changes") if isinstance(d.get("changes"), dict) else d
                self.bookings.setdefault(bid, {"booking_id": bid}).update(upd)
                if t == "booking.changed":
                    self.posted.discard(bid)
                    self.claimed.pop(bid, None)
        elif t == "guest.arrived":
            self.arrived.add(d.get("booking_id"))
            self.arrived_at[d.get("booking_id")] = self.now if self.now is not None else 0
            self.last_bookings = 0
        elif t == "guest.checked_out":
            self.claimed.pop(d.get("booking_id"), None)
        elif t == "message.received":
            self.msgs.append({"id": d["message_id"], "booking": d.get("booking_id"),
                              "text": d.get("text", ""), "at": to_min(at) or self.now or 0})
        elif t == "cleaning.finished":
            self.cleaning.pop(str(d.get("room")), None)
        elif t == "repair.finished":
            self.repairing = None
        elif t == "notice":
            text = d.get("text", str(d))
            self.notices.append(text)
            self.on_notice(text)
            banner = "!" * 70
            print(f"\n{banner}\nNOTICE (hotel time {self.now}): {text}\n{banner}\n")
            with open("notices.log", "a") as f:
                f.write(f"{self.now}: {text}\n")

    def on_notice(self, text):
        rooms = set(re.findall(r"\b([1-4]0[1-5])\b", text))
        tm = to_min(re.search(r"\d{1,2}:\d{2}", text).group(0)) if re.search(r"\d{1,2}:\d{2}", text) else None
        if tm is None:
            m = re.search(r"(\d+)\s*(hour|hr|minute|min)", text, re.I)
            if m and self.now is not None:
                tm = self.now + int(m.group(1)) * (60 if m.group(2).lower().startswith("h") else 1)
        low = text.lower()
        if rooms and re.search(r"above|below|every floor|all floors|directly|underneath|beneath", low):
            for rm in list(rooms):
                for fl in "1234":
                    rooms.add(fl + rm[1:])
        if re.search(r"stay empty|rest of the day|all day|for today|today\b|remain empty|until further", low)\
                and not re.search(r"one hour|for an hour|for \d+ (hour|min)", low):
            self.inspect_permanent = True
        self.inspect_clean = "clean" in low
        if rooms:
            self.inspect_rooms |= rooms
            self.inspect_deadline = tm
            for bid, rm in list(self.claimed.items()):
                if rm in rooms:
                    self.claimed.pop(bid)
                    self.posted.discard(bid)
            print(f"[inspection] rooms {sorted(rooms)} must be empty+clean by {tm}")
        else:
            print("[inspection] could not read room numbers from notice - handle by hand!")

    def handle_inspection(self):
        if not self.inspect_rooms:
            return
        if (not self.inspect_permanent and self.inspect_deadline is not None and self.now is not None
                and self.now > self.inspect_deadline + 60):
            print("[inspection] over, releasing rooms")
            self.inspect_rooms = set()
            return
        for num in sorted(self.inspect_rooms):
            r = self.rooms.get(num)
            if not r:
                continue
            guest = r.get("occupied_by")
            if guest:
                b = self.bookings.get(guest) or {"booking_id": guest, "room_type": r["type"]}
                cands = [x for x in self.rooms.values() if self.room_ok(x, b, strict=True)]
                if cands:
                    best = min(cands, key=lambda x: self.score_room(x, b, comment_prefs(b.get("comment"))))
                    res = api("POST", "/assign", {"booking_id": guest, "room": best["room"]})
                    if not res.get("error"):
                        self.claimed[guest] = str(best["room"])
                        print(f"[inspection-move] {guest} {num} -> {best['room']}")
                else:
                    print(f"[inspection] no room to move {guest} out of {num}")
            elif self.inspect_clean and not r.get("clean") and not r.get("cleaner_inside") and num not in self.cleaning:
                res = api("POST", "/clean", {"room": num})
                if not res.get("error"):
                    self.cleaning[num] = self.now or 0
                    print(f"[inspection-clean] {num}")


    def room_ok(self, r, b, strict=True):
        need_ = need(b)
        num = str(r["room"])
        if num in self.inspect_rooms:
            return False
        if RANK.get(r["type"], 1) < need_:
            return False
        if floor1_only(b) and int(r["floor"]) != 1:
            return False
        if r.get("occupied_by") not in (None, b["booking_id"]):
            return False
        if strict and (not r.get("clean") or r.get("cleaner_inside")):
            return False
        taken = {rm for bid, rm in self.claimed.items() if bid != b["booking_id"]}
        return num not in taken

    def score_room(self, r, b, prefs):
        s = (RANK.get(r["type"], 1) - need(b)) * 10
        fl = int(r["floor"])
        if prefs.get("pref_floor"):
            s += abs(fl - prefs["pref_floor"]) * 3
        elif prefs.get("floor") == "high":
            s += (4 - fl) * 3
        elif prefs.get("floor") == "low":
            s += (fl - 1) * 3
        if b.get("_unknown"):
            s += (fl - 1) * 2
        if fl in (prefs.get("avoid_floors") or []):
            s += 50
        if b.get("children") and RANK.get(r["type"], 1) < 2:
            s += 20
        return s

    def ensure_arrivals(self):
        for bid in list(self.arrived):
            if any(r.get("occupied_by") == bid for r in self.rooms.values()):
                self.arrived.discard(bid)
                continue
            t0 = self.arrived_at.setdefault(bid, self.now if self.now is not None else 0)
            if self.now is not None and self.now - t0 > 40:
                print(f"[arrival-check] giving up on {bid} (waited >30 min, guest has left)")
                self.arrived.discard(bid)
                continue
            last = self.attempt.get(bid)
            if last is not None and self.now is not None and self.now - last < 4:
                continue
            self.attempt[bid] = self.now if self.now is not None else 0
            if bid not in self.bookings:
                self.refresh_bookings()
            b = self.bookings.get(bid)
            if not b or not b.get("room_type"):
                print(f"[arrival-check] UNKNOWN booking {bid}: known={len(self.bookings)}; assuming a double to be safe")
                b = {**(b or {}), "booking_id": bid, "room_type": "double", "_unknown": True}
            print(f"[arrival-check] {bid} has no room. booking={json.dumps(b)[:250]}")
            prefs = comment_prefs(b.get("comment"))
            strict = [x for x in self.rooms.values() if self.room_ok(x, b, strict=True)]
            pool = strict or [x for x in self.rooms.values() if self.room_ok(x, b, strict=False)
                              and not x.get("cleaner_inside")]
            if not pool:
                print(f"[arrival-check] NO ROOM at all for {bid}")
                continue
            r = min(pool, key=lambda x: self.score_room(x, b, prefs))
            self.claimed[bid] = str(r["room"])
            if r.get("clean") and not r.get("cleaner_inside"):
                res = api("POST", "/assign", {"booking_id": bid, "room": r["room"]})
                if not res.get("error"):
                    self.posted.add(bid)
                    print(f"[arrival-assign] {bid} -> {r['room']}")
            else:
                print(f"[arrival-reserve] {bid} -> {r['room']} (cleaning first)")

    def upgrade_inhouse(self):
        for b in self.bookings.values():
            bid = b["booking_id"]
            room = str(b.get("room") or "")
            r = self.rooms.get(room)
            if not r or r.get("occupied_by") != bid or bid in self.moved:
                continue
            if RANK.get(r["type"], 1) >= need(b) and (not floor1_only(b) or int(r["floor"]) == 1):
                continue
            cands = [x for x in self.rooms.values() if self.room_ok(x, b, strict=True)]
            if cands:
                best = min(cands, key=lambda x: self.score_room(x, b, comment_prefs(b.get("comment"))))
                res = api("POST", "/assign", {"booking_id": bid, "room": best["room"]})
                if not res.get("error"):
                    self.moved.add(bid)
                    self.claimed[bid] = str(best["room"])
                    print(f"[move] {bid} {room} -> {best['room']} because comment: {b.get('comment')}")

    def assign(self):
        self.upgrade_inhouse()
        due = []
        for b in self.bookings.values():
            bid = b["booking_id"]
            st = str(b.get("status", "")).lower()
            if st in ("cancelled", "canceled", "checked_out", "no_show", "left", "departed"):
                continue
            if b.get("checkout_due") or st in ("checked_in", "in_house", "staying", "arrived_in_room"):
                continue
            if bid in self.posted:
                continue
            arr = to_min(b.get("arrival_time"))
            if bid in self.arrived or arr is None or self.now is None or arr - self.now <= 180:
                due.append((arr if arr is not None else 0, b))
        for _, b in sorted(due, key=lambda x: (x[1]["booking_id"] not in self.arrived, x[0])):
            bid = b["booking_id"]
            prefs = comment_prefs(b.get("comment"))

            target = self.claimed.get(bid) or (str(b["room"]) if b.get("room") else None)
            r = self.rooms.get(str(target)) if target else None
            if not (r and self.room_ok(r, b, strict=False)):
                strict = [x for x in self.rooms.values() if self.room_ok(x, b, strict=True)]
                loose = [x for x in self.rooms.values() if self.room_ok(x, b, strict=False)
                         and not x.get("cleaner_inside")]
                pool = strict or loose
                if not pool:
                    print(f"[assign] NO ROOM for {bid} need={need(b)} floor1={floor1_only(b)} comment={b.get('comment')!r} "
                          f"rooms={[(k, v.get('occupied_by'), v.get('clean'), v.get('cleaner_inside')) for k, v in self.rooms.items()]}")
                    continue
                r = min(pool, key=lambda x: self.score_room(x, b, prefs))
            num = str(r["room"])
            self.claimed[bid] = num
            if r.get("clean") and not r.get("cleaner_inside"):
                res = api("POST", "/assign", {"booking_id": bid, "room": r["room"]})
                if not res.get("error"):
                    self.posted.add(bid)
                    print(f"[assign] {bid} -> {num} (comment: {b.get('comment')})")
            else:
                print(f"[reserve] {bid} -> {num} (needs cleaning first)")


    def clean(self):
        wanted = {rm for rm in self.claimed.values()}
        dirty = [r for r in self.rooms.values()
                 if not r.get("clean") and r.get("occupied_by") is None and not r.get("cleaner_inside")
                 and str(r["room"]) not in self.cleaning]

        dirty.sort(key=lambda r: (str(r["room"]) not in self.inspect_rooms, str(r["room"]) not in wanted, str(r["room"])))
        busy = sum(1 for r in self.rooms.values() if r.get("cleaner_inside")) or len(self.cleaning)
        for r in dirty:
            if busy >= 2:
                break
            if r.get("occupied_by"):
                continue
            res = api("POST", "/clean", {"room": r["room"]})
            if res.get("error"):
                continue
            self.cleaning[str(r["room"])] = self.now or 0
            busy += 1
            print(f"[clean] {r['room']}")

        for rm, st in list(self.cleaning.items()):
            if self.now is not None and self.now - st > 60:
                del self.cleaning[rm]


    def messages(self):

        self.msgs.sort(key=lambda m: (not classify_message(m["text"])[1], m["at"]))
        for m in list(self.msgs):
            topics, esc = classify_message(m["text"])
            llm = llm_json("Hotel guest message: " + repr(m["text"]) +
                           "\nReturn {\"topics\": [subset of room_problem,noise,late_arrival,early_checkin,"
                           "refund,lost_property,safety,question], \"escalate\": bool (true if guest wants money back "
                           "or anyone could get hurt)}")
            if llm and llm.get("topics"):
                topics, esc = llm["topics"], bool(llm.get("escalate"))
            res = api("POST", "/reply", {"message_id": m["id"], "text": reply_text(topics, esc, m["text"]),
                                         "topics": topics, "escalate": esc})
            if res.get("error") and "already" not in str(res.get("error")).lower():
                continue
            self.msgs.remove(m)
            print(f"[reply] {m['id']} {topics} esc={esc}")
            if "room_problem" in topics:
                bk = self.bookings.get(m["booking"]) or {}
                room = None
                for r in self.rooms.values():
                    if r.get("occupied_by") == m["booking"]:
                        room = r["room"]
                room = room or self.claimed.get(m["booking"]) or bk.get("room")
                if room and str(room) not in [str(x) for x in self.repairs] and str(room) != str(self.repairing):
                    if "safety" in topics:
                        self.repairs.insert(0, room)
                    else:
                        self.repairs.append(room)
            if "safety" in topics and "room_problem" not in topics:
                pass

    def repair(self):
        if self.repairing is None and self.repairs:
            room = self.repairs.pop(0)
            res = api("POST", "/repair", {"room": room})
            if res.get("error"):
                self.repairs.insert(0, room)
                return
            self.repairing = room
            print(f"[repair] {room}")

    def skip_old_events(self):
        for _ in range(200):
            d = api("GET", f"/events?after={self.after}")
            if d.get("error"):
                break
            evs = as_list(d, "events")
            for e in evs:
                self.seen.add(str(e.get("event_id")))
                if e.get("type") == "notice":
                    print("[resume] earlier notice:", e.get("data"))
            nxt = d.get("next")
            if nxt is not None:
                self.after = nxt
            elif evs:
                self.after = evs[-1]["event_id"]
            if len(evs) < 50:
                break
        print(f"[resume] skipped old events, cursor={self.after}")

    def run(self):
        self.refresh_rooms()
        self.refresh_bookings()
        if "--resume" in sys.argv:
            self.skip_old_events()
        if "--block" in sys.argv:
            self.inspect_rooms |= set(sys.argv[sys.argv.index("--block") + 1].split(","))
            self.inspect_permanent = True
            self.inspect_clean = False
            print(f"[block] rooms {sorted(self.inspect_rooms)} blocked all day; guests will be moved out")
        while True:
            st = api("GET", "/status")
            self.tick_time(st)
            if isinstance(st, dict) and (st.get("finished") or st.get("done") or st.get("status") in ("finished", "closed")):
                print("Day finished:", st)
                break
            self.poll_events()
            self.refresh_rooms()
            if time.time() - self.last_bookings > 8:
                self.refresh_bookings()
            self.messages()
            self.repair()
            self.handle_inspection()
            self.assign()
            self.ensure_arrivals()
            self.clean()
            time.sleep(1)


if __name__ == "__main__":
    Hotel().run()
