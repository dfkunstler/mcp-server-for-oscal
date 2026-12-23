import zoneinfo, datetime
zs = zoneinfo.available_timezones(); print(len(zs))
offs=set()
for z in zs:
    tz=zoneinfo.ZoneInfo(z)
    for y in range(1970,2027):
        for mth in (1,4,7,10):
            o=datetime.datetime(y,mth,15,12,tzinfo=tz).utcoffset()
            offs.add(int(o.total_seconds()//60))
print(sorted(offs))
