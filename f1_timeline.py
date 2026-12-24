"""Bounded lookup of the last four visible danmu cards on a sorted timeline."""
import bisect

def visible_indices(times, t):
    end=bisect.bisect_right(times,t+1e-7)
    return [i for i in range(max(0,end-4),end) if t < times[i]+25]
