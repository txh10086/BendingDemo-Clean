/* Registration-only sidebar; collapse to a compact icon rail without recreating controls. */
'use strict';
globalThis.RegistrationSidebar=(()=>{
    const get=id=>document.getElementById(id),app=get('appShell'),sidebar=get('registrationSidebar');
    const content=get('registrationSidebarContent'),rail=get('registrationSidebarRail'),toggle=get('toggleRegistrationSidebar');
    if(!app||!sidebar||!content||!rail||!toggle)return {setStage(){}};
    const entries=[
        ['sidebarMatching','自动 3D 匹配','M4 4h6v6H4zM14 14h6v6h-6zM14 4h6v6h-6zM4 14h6v6H4z'],
        ['sidebarProject','导入 / 导出工程','M3 7h7l2 2h9v11H3zM3 7V4h7l2 3M12 12v5m-2-2 2 2 2-2'],
        ['sidebarParts','工件筛选','M4 4h16l-6 7v7l-4 2v-9z'],
        ['sidebarCamera','视角','M3 12s3-6 9-6 9 6 9 6-3 6-9 6-9-6-9-6zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6'],
        ['sidebarAxes','位姿坐标轴','M5 19V4m0 15h15M5 19l11-11M3 6l2-2 2 2m11 11 2 2-2 2M13 8h3v3'],
        ['sidebarLayers','点云图层','m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5'],
        ['sidebarRaw','原始点云','M5 5h1m5 0h1m5 0h1M5 11h1m5 0h1m5 0h1M5 17h1m5 0h1m5 0h1'],
        ['sidebarPose','当前位姿 / 位姿导出','M8 3h8v4H8zM8 5H5v16h14V5h-3M8 12h8M8 16h5'],
        ['sidebarQuality','配准质量 / 工件卡片','M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6zM8 12l3 3 5-6']
    ];
    let stage='registration',collapsed=false,savedScroll=0;
    try{collapsed=localStorage.getItem('viewer-registration-sidebar-collapsed')==='true';}catch{}
    const chevron=right=>'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+(right?'M9 5 16 12l-7 7':'M15 5 8 12l7 7')+'"/></svg>';
    function apply(){
        const isRegistration=stage==='registration';
        sidebar.hidden=!isRegistration;
        app.classList.toggle('workflow-page',!isRegistration);
        app.classList.toggle('sidebar-collapsed',collapsed);
        content.hidden=collapsed;rail.hidden=!collapsed;
        toggle.setAttribute('aria-expanded',String(!collapsed));
        const label=collapsed?'展开配准侧栏':'收起配准侧栏';
        toggle.title=label;toggle.setAttribute('aria-label',label);toggle.innerHTML=chevron(collapsed);
        if(isRegistration&&typeof schedule==='function')schedule();
    }
    function setCollapsed(value){
        if(!collapsed&&value)savedScroll=content.scrollTop;
        collapsed=!!value;apply();
        if(!collapsed)content.scrollTop=savedScroll;
        try{localStorage.setItem('viewer-registration-sidebar-collapsed',String(collapsed));}catch{}
    }
    for(const [id,label,icon] of entries){
        const button=document.createElement('button');button.type='button';button.className='sidebar-rail-button';button.title=label;button.setAttribute('aria-label',label);
        button.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icon+'"/></svg>';
        button.onclick=()=>{
            setCollapsed(false);const section=get(id);if(!section)return;
            if(section.tagName==='DETAILS')section.open=true;
            content.scrollTop=Math.max(0,section.offsetTop-content.offsetTop-8);
        };
        rail.appendChild(button);
    }
    toggle.onclick=()=>setCollapsed(!collapsed);
    apply();
    return {setStage(value){stage=value;apply();},setCollapsed,get collapsed(){return collapsed;}};
})();
