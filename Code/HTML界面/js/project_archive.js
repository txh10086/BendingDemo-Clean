/* Local ZIP/PLY primitives for portable registration projects. No network dependencies. */
'use strict';
globalThis.RegistrationArchive=(()=>{
    const encoder=new TextEncoder(),decoder=new TextDecoder('utf-8',{fatal:true});
    const crcTable=Uint32Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=c&1?0xEDB88320^(c>>>1):c>>>1;return c>>>0;});
    function crc32(bytes){let c=0xFFFFFFFF;for(const b of bytes)c=crcTable[(c^b)&255]^(c>>>8);return (c^0xFFFFFFFF)>>>0;}
    function safePath(name){if(typeof name!=='string'||!name||name.includes('\\')||name.startsWith('/')||name.includes(':')||name.split('/').some(p=>!p||p==='.'||p==='..')||/[\x00-\x1F]/.test(name))throw Error('工程内文件路径无效：'+name);return name;}
    function fromBase64(text){const raw=atob(text),out=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)out[i]=raw.charCodeAt(i);return out;}
    function toBase64(bytes){let result='';for(let i=0;i<bytes.length;i+=32768)result+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(result);}
    async function bytes(value){if(value instanceof Uint8Array)return value;if(value instanceof ArrayBuffer)return new Uint8Array(value);if(typeof value==='string')return encoder.encode(value);return new Uint8Array(await value.arrayBuffer());}
    async function writeZip(entries,onProgress=()=>{}){
        const chunks=[],central=[],seen=new Set();let offset=0;
        if(entries.length>65535)throw Error('工程文件数超过 ZIP 限制');
        for(let i=0;i<entries.length;i++){
            const entry=entries[i],name=encoder.encode(safePath(entry.name)),data=await bytes(entry.data);
            if(seen.has(entry.name))throw Error('重复工程文件：'+entry.name);seen.add(entry.name);
            if(name.length>65535||data.length>=0xFFFFFFFF||offset+data.length+name.length+30>=0xFFFFFFFF)throw Error('工程超出 4 GB ZIP 容量限制');
            const crc=crc32(data),local=new Uint8Array(30+name.length),v=new DataView(local.buffer);
            v.setUint32(0,0x04034B50,true);v.setUint16(4,20,true);v.setUint16(6,0x800,true);v.setUint16(12,0x21,true);v.setUint32(14,crc,true);v.setUint32(18,data.length,true);v.setUint32(22,data.length,true);v.setUint16(26,name.length,true);local.set(name,30);
            const directory=new Uint8Array(46+name.length),d=new DataView(directory.buffer);
            d.setUint32(0,0x02014B50,true);d.setUint16(4,20,true);d.setUint16(6,20,true);d.setUint16(8,0x800,true);d.setUint16(14,0x21,true);d.setUint32(16,crc,true);d.setUint32(20,data.length,true);d.setUint32(24,data.length,true);d.setUint16(28,name.length,true);d.setUint32(42,offset,true);directory.set(name,46);
            chunks.push(local,data);central.push(directory);offset+=local.length+data.length;
            onProgress(i+1,entries.length);await new Promise(resolve=>setTimeout(resolve,0));
        }
        const centralSize=central.reduce((sum,v)=>sum+v.length,0),end=new Uint8Array(22),e=new DataView(end.buffer);
        if(offset+centralSize+22>=0xFFFFFFFF)throw Error('工程超出 4 GB ZIP 容量限制');
        e.setUint32(0,0x06054B50,true);e.setUint16(8,entries.length,true);e.setUint16(10,entries.length,true);e.setUint32(12,centralSize,true);e.setUint32(16,offset,true);
        return new Blob([...chunks,...central,end],{type:'application/zip'});
    }
    async function readZip(file){
        const data=await bytes(file),view=new DataView(data.buffer,data.byteOffset,data.byteLength);let end=-1;
        for(let p=data.length-22;p>=Math.max(0,data.length-65557);p--)if(view.getUint32(p,true)===0x06054B50&&p+22+view.getUint16(p+20,true)===data.length){end=p;break;}
        if(end<0)throw Error('不是完整的 ZIP 文件');
        if(view.getUint16(end+4,true)||view.getUint16(end+6,true))throw Error('不支持分卷 ZIP');
        const count=view.getUint16(end+10,true),start=view.getUint32(end+16,true),size=view.getUint32(end+12,true);
        if(count===65535||start===0xFFFFFFFF||start+size>end)throw Error('不支持 ZIP64 或工程索引损坏');
        const files=new Map();let pos=start,total=0;
        for(let i=0;i<count;i++){
            if(pos+46>end||view.getUint32(pos,true)!==0x02014B50)throw Error('ZIP 文件索引损坏');
            const flags=view.getUint16(pos+8,true),method=view.getUint16(pos+10,true),crc=view.getUint32(pos+16,true),compressed=view.getUint32(pos+20,true),uncompressed=view.getUint32(pos+24,true),n=view.getUint16(pos+28,true),extra=view.getUint16(pos+30,true),comment=view.getUint16(pos+32,true),local=view.getUint32(pos+42,true);
            if(pos+46+n+extra+comment>start+size)throw Error('ZIP 文件名索引损坏');
            const name=decoder.decode(data.subarray(pos+46,pos+46+n));pos+=46+n+extra+comment;
            if(name.endsWith('/'))continue;
            safePath(name);if(files.has(name))throw Error('ZIP 含重复文件：'+name);
            total+=uncompressed;if(total>3*1024**3)throw Error('解包数据超过浏览器工程的 3 GB 限制');
            if(flags&1||![0,8].includes(method))throw Error('不支持加密或该 ZIP 压缩方式');
            if(local+30>start||view.getUint32(local,true)!==0x04034B50)throw Error('ZIP 本地文件头损坏');
            const payload=local+30+view.getUint16(local+26,true)+view.getUint16(local+28,true);
            if(payload+compressed>start)throw Error('ZIP 文件数据不完整');
            files.set(name,{size:uncompressed,async bytes(){
                let result=data.subarray(payload,payload+compressed);
                if(method===8){
                    if(typeof DecompressionStream==='undefined')throw Error('请使用新版 Edge / Chrome 读取压缩 ZIP');
                    const stream=new Blob([result]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
                    result=new Uint8Array(await new Response(stream).arrayBuffer());
                }
                if(result.length!==uncompressed||crc32(result)!==crc)throw Error('ZIP 文件校验失败：'+name);
                return result;
            }});
        }
        return {files,async get(name){const file=files.get(name);if(!file)throw Error('工程缺少文件：'+name);return file.bytes();},async json(name){return JSON.parse(decoder.decode(await this.get(name)).replace(/^\uFEFF/,''));}};
    }
    const types={char:['getInt8','setInt8',1],uchar:['getUint8','setUint8',1],short:['getInt16','setInt16',2],ushort:['getUint16','setUint16',2],int:['getInt32','setInt32',4],uint:['getUint32','setUint32',4],float:['getFloat32','setFloat32',4],double:['getFloat64','setFloat64',8]};
    for(const [alias,name] of Object.entries({int8:'char',uint8:'uchar',int16:'short',uint16:'ushort',int32:'int',uint32:'uint',float32:'float',float64:'double'}))types[alias]=types[name];
    function plyHeader(data){
        let end=-1;for(let i=0;i<Math.min(data.length,1048576)-10;i++)if(data[i]===101&&new TextDecoder().decode(data.subarray(i,i+10))==='end_header'){end=i+10;while(end<data.length&&data[end]!==10)end++;if(end<data.length)end++;break;}
        if(end<0)throw Error('PLY 缺少 end_header');
        const text=new TextDecoder().decode(data.subarray(0,end)),lines=text.split(/\r?\n/);
        if(lines[0].trim()!=='ply')throw Error('不是 PLY 点云');
        const format=text.match(/^format\s+(\S+)/m)?.[1],count=Number(text.match(/^element\s+vertex\s+(\d+)/m)?.[1]);
        if(!['ascii','binary_little_endian','binary_big_endian'].includes(format)||!Number.isSafeInteger(count)||count<0)throw Error('PLY 编码或顶点数无效');
        let vertex=false,first=true,stride=0;const props=[];
        for(const line of lines){const p=line.trim().split(/\s+/);if(p[0]==='element'){if(first&&p[1]!=='vertex')throw Error('PLY 首元素必须为 vertex');first=false;vertex=p[1]==='vertex';}else if(p[0]==='property'&&vertex){if(p.length!==3||!types[p[1]])throw Error('PLY 顶点仅支持标量字段');props.push({type:p[1],name:p[2],offset:stride,index:props.length});stride+=types[p[1]][2];}}
        const xyz=['x','y','z'].map(name=>props.find(p=>p.name===name));if(xyz.some(p=>!p))throw Error('PLY 缺少 XYZ');
        return {end,format,count,props,xyz,stride};
    }
    function transformPly(data,matrix){
        const h=plyHeader(data),normalNames=[['nx','ny','nz'],['normal_x','normal_y','normal_z']];
        if(h.xyz.some(p=>!['float','double','float32','float64'].includes(p.type)))throw Error('模板 PLY 坐标需要浮点类型');
        const groups=[{props:h.xyz,position:true},...normalNames.map(names=>({props:names.map(name=>h.props.find(p=>p.name===name))})).filter(g=>g.props.every(Boolean))];
        const transform=(values,position)=>[0,1,2].map(r=>matrix[r*4]*values[0]+matrix[r*4+1]*values[1]+matrix[r*4+2]*values[2]+(position?matrix[r*4+3]:0));
        if(h.format==='ascii'){
            const lines=new TextDecoder().decode(data.subarray(h.end)).split(/\r?\n/);
            if(lines.length<h.count)throw Error('PLY 顶点数据不完整');
            for(let i=0;i<h.count;i++){const values=lines[i].trim().split(/\s+/);if(values.length<h.props.length)throw Error('PLY 顶点行不完整');for(const g of groups){const source=g.props.map(p=>Number(values[p.index]));if(!source.every(Number.isFinite))throw Error('PLY 坐标或法线无效');const out=transform(source,g.position);g.props.forEach((p,k)=>values[p.index]=String(out[k]));}lines[i]=values.join(' ');}
            const body=encoder.encode(lines.join('\n')),output=new Uint8Array(h.end+body.length);output.set(data.subarray(0,h.end));output.set(body,h.end);return output;
        }
        if(h.end+h.count*h.stride>data.length)throw Error('PLY 顶点数据不完整');
        const output=data.slice(),view=new DataView(output.buffer,output.byteOffset,output.byteLength),little=h.format==='binary_little_endian';
        for(let i=0;i<h.count;i++)for(const g of groups){const base=h.end+i*h.stride,source=g.props.map(p=>view[types[p.type][0]](base+p.offset,little));if(!source.every(Number.isFinite))throw Error('PLY 坐标或法线无效');const out=transform(source,g.position);g.props.forEach((p,k)=>view[types[p.type][1]](base+p.offset,out[k],little));}
        return output;
    }
    return {writeZip,readZip,fromBase64,toBase64,bytes,transformPly,plyHeader,crc32};
})();
