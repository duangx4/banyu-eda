"""Two-dimensional odd-mode electrostatic estimate. All dimensions in micrometres."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from x1 import OUT, save


def capacitance(width, gap, height, mesh, er, boundary=2600):
    # Nonuniform mesh. Ground at y=0, anti-symmetry at x=0; remote boundaries insulated.
    def grid(stops):
        return np.concatenate([np.linspace(a,b,int(np.ceil((b-a)/step)),endpoint=False)
                               for (a,step),(b,_) in zip(stops,stops[1:])]+[np.array([boundary])])
    left=gap/2;right=left+width
    x=grid([(0,mesh),(left,mesh),(right,mesh),(right+200,mesh*5),(boundary,0)])
    y=grid([(0,mesh),(height,mesh),(height+35,mesh),(height+235,mesh*5),(boundary,0)])
    X,Y=np.meshgrid(x,y); ids=np.arange(X.size).reshape(X.shape)
    trace=(X>=left)&(X<=right)&(Y>=height)&(Y<=height+35)
    fixed=((X==0)|(Y==0)|trace).ravel();v=trace.astype(float).ravel()
    dx,dy=np.diff(x)[None,:],np.diff(y)[:,None]
    eps=np.where(y[1:,None]<=height,er,1.)
    a,b,c,d=ids[:-1,:-1],ids[:-1,1:],ids[1:,:-1],ids[1:,1:]
    src=np.stack([a,c,a,b]).ravel();dst=np.stack([b,d,c,d]).ravel()
    wh=eps*dy/dx/2;wv=eps*dx/dy/2
    weights=np.stack([wh,wh,wv,wv]).ravel()
    mat=coo_matrix((np.r_[weights,weights,-weights,-weights],
        (np.r_[src,dst,src,dst],np.r_[src,dst,dst,src])),shape=(v.size,v.size)).tocsr()
    v[~fixed]=spsolve(mat[~fixed][:,~fixed],-(mat@v)[~fixed])
    return 8.8541878128e-12*(v@(mat@v))


def zdiff(width,gap,height,mesh,er=4.2,boundary=2600):
    air=capacitance(width,gap,height,mesh,1,boundary)
    loaded=capacitance(width,gap,height,mesh,er,boundary)
    return 2/(299792458*np.sqrt(air*loaded))


if __name__=='__main__':
    results=[]
    for w,s in [(180,320),(200,1300),(140,360)]:
        for h in [80,100,120,150,200]:
            z=zdiff(w,s,h,5);coarse=zdiff(w,s,h,10)
            results.append(dict(w=w,gap=s,h=h,ohm=round(z,2),coarse=round(coarse,2)))
            print(w,s,h,round(z,2),round(coarse,2),flush=True)
    print('boundary check',zdiff(180,320,100,5,boundary=4000))
    save(OUT/'impedance.json',results)
