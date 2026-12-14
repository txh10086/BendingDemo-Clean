/* Display coordinates only; never transform stored geometry or planning inputs. */
export const UP_AXES = ['-Z','+Z','+Y','-Y','+X','-X'];

export function viewFrame(axis='+Z') {
 if(!UP_AXES.includes(axis))throw Error('未知场景朝上方向');
 const k='XYZ'.indexOf(axis[1]),sign=axis[0]==='+'?1:-1;
 const up=[0,0,0];up[k]=sign;
 const right=k===0?[0,1,0]:[1,0,0];
 const back=[up[1]*right[2]-up[2]*right[1],up[2]*right[0]-up[0]*right[2],up[0]*right[1]-up[1]*right[0]];
 return {axis,up,right,back,index:k,sign};
}

export function floorPosition(lo,hi,axis,margin=12) {
 const f=viewFrame(axis),position=lo.map((v,k)=>(v+hi[k])/2);
 position[f.index]=(f.sign>0?lo[f.index]:hi[f.index])-f.sign*margin;
 return position;
}
