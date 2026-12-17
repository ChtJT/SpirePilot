"use strict";
// An IPv4 invitation fits in a version 3-L QR symbol (one data block).
// Generate it in the host browser so no invitation is ever sent to a QR service.
function inviteCode(url) {
  const bytes = new TextEncoder().encode(url);
  if (bytes.length > 53) return "";
  const bits = [];
  function append(value, width) {
    for (let i=width-1;i>=0;i--) bits.push((value >> i) & 1);
  }
  append(4,4);             // Byte mode.
  append(bytes.length,8);
  for (const n of bytes) append(n,8);
  append(0,4);
  const block = [];
  for (let i=0;i<bits.length;i+=8) {
    block.push(bits.slice(i,i+8).reduce((v,b)=>v*2+b,0));
  }
  for (let i=0;block.length<55;i++) block.push(i%2 ? 0x11 : 0xec);

  // Reed-Solomon parity over GF(256), with 15 error-correction codewords.
  function product(x,y) {
    let result=0;
    while (y) {
      if (y&1) result^=x;
      x=(x<<1)^((x&128)?0x11d:0);
      y>>=1;
    }
    return result;
  }
  let generator=[1], root=1;
  for (let i=0;i<15;i++) {
    generator.push(0);
    for (let j=i+1;j>0;j--) generator[j]^=product(generator[j-1],root);
    root=product(root,2);
  }
  const encoded=block.concat(Array(15).fill(0));
  for (let i=0;i<block.length;i++) {
    const lead=encoded[i];
    for (let j=0;j<generator.length;j++) encoded[i+j]^=product(lead,generator[j]);
  }
  bits.length=0;
  for (const value of block.concat(encoded.slice(55))) append(value,8);

  const size=29;
  const grid=Array.from({length:size},()=>Array(size).fill(null));
  const put=(x,y,v)=>{grid[y][x]=Number(v);};
  function square(x,y,r) {
    for (let dy=-r;dy<=r;dy++) for (let dx=-r;dx<=r;dx++) {
      if (x+dx<0 || y+dy<0 || x+dx>=size || y+dy>=size) continue;
      const distance=Math.max(Math.abs(dx),Math.abs(dy));
      put(x+dx,y+dy,r===4 ? distance!==2 && distance!==4 : distance!==1);
    }
  }
  square(3,3,4);
  square(25,3,4);
  square(3,25,4);
  square(22,22,2);
  for (let i=8;i<21;i++) {
    put(i,6,i%2===0);
    put(6,i,i%2===0);
  }
  // Format word for level L and mask 0.
  const bit=i=>(0x77c4>>i)&1;
  for (let i=0;i<6;i++) put(8,i,bit(i));
  put(8,7,bit(6));
  put(8,8,bit(7));
  put(7,8,bit(8));
  for (let i=9;i<15;i++) put(14-i,8,bit(i));
  for (let i=0;i<8;i++) put(28-i,8,bit(i));
  for (let i=8;i<15;i++) put(8,14+i,bit(i));
  put(8,21,1);
  let cursor=0, upwards=true;
  for (let col=28;col>0;col-=2) {
    if (col===6) col--;
    for (let row=0;row<size;row++) {
      const y=upwards ? size-1-row : row;
      for (const x of [col,col-1]) {
        if (grid[y][x]!==null) continue;
        put(x,y,(bits[cursor++]||0)^Number((x+y)%2===0));
      }
    }
    upwards=!upwards;
  }
  let path="";
  grid.forEach((row,y)=>row.forEach((v,x)=>{if (v) path+="M"+x+" "+y+"h1v1h-1z";}));
  return '<svg class="qr" viewBox="-4 -4 37 37" shape-rendering="crispEdges" role="img" aria-label="队友邀请二维码">'+
    '<rect x="-4" y="-4" width="37" height="37" fill="white"/><path fill="black" d="'+path+'"/></svg>';
}
