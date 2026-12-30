"""Simple straight-sided, single-ring geometry for dependency-free verification."""
from math import isfinite,fsum
def cross(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
def intersects(a,b,c,d):
    if any(max(a[i],b[i])<min(c[i],d[i]) or max(c[i],d[i])<min(a[i],b[i]) for i in range(2)):return False
    return cross(a,b,c)*cross(a,b,d)<=0 and cross(c,d,a)*cross(c,d,b)<=0
class Polygon:
    def __init__(self,points):
        p=[tuple(x) for x in points]
        if p and p[0]==p[-1]:p.pop()
        n=len(p)
        if n>2500:raise ValueError("复杂边界请安装 Shapely 后检查")
        if any(len(x)!=2 or not all(isfinite(i) for i in x) for x in p):raise ValueError("坐标无效")
        self.area=abs(fsum(cross(p[0],p[i-1],p[i]) for i in range(2,n)))/2
        self.is_valid=n>=3 and len(set(p))==n and self.area>0
        for i in range(n):
            a,b,c=p[i-2],p[i-1],p[i]
            if cross(a,b,c)==0 and sum((a[k]-b[k])*(c[k]-b[k]) for k in (0,1))>0:self.is_valid=False
            for j in range(i+2,n):
                if i==0 and j==n-1:continue
                if intersects(p[i-1],p[i],p[j-1],p[j]):self.is_valid=False;return
