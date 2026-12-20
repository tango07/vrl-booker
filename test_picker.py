from picker import pick_bus, first_time
cards = ["VRL Sleeper 20:30 -> 05:15 Rs900", "VRL AC 9:45 PM 6:30 AM", "Non-AC 23:50 07:00", "no time here"]
assert first_time(cards[1]) == 21*60+45
assert pick_bus(cards, "21:00", 60) == 0          # 20:30 (30m) beats 21:45 (45m)
assert pick_bus(cards, "21:00", 10) is None
assert pick_bus(["00:10 x"], "23:55", 30) == 0     # wraps past midnight
print("ok")
