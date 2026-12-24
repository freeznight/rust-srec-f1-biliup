"""Finite timestamps outside the validated segment interval are omitted from derivatives only."""
import math
def classify(p,duration):
 t=float(p.split(',')[0])
 if not math.isfinite(t) or not math.isfinite(duration) or duration<=0:raise ValueError('invalid danmu timestamp or segment duration')
 return t,0<=t<=duration
