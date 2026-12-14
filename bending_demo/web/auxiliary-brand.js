(() => {
 const header=document.createElement('div');header.className='auxiliary-brand';
 const logo=document.createElement('a');logo.href='/';logo.innerHTML='<img src="/brand/liupanshan-horizontal.png" alt="六盘山实验室">';
 const titles={'layout-benchmark.html':'历史布局评测','assembly-review.html':'执行器接法与提速','reliability.html':'可靠性复测'};
 const name=document.createElement('span');name.textContent='弯管轨迹规划 · '+(titles[location.pathname.split('/').pop()]||document.title.split(' · ')[0]);
 const back=document.createElement('a');back.href='/';back.textContent='返回工作台';back.className='auxiliary-back';
 header.append(logo,name,back);document.body.prepend(header);document.body.classList.add('auxiliary-page');
})();
