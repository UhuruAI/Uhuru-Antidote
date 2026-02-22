"""Web admin dashboard for Antidote.

Serves a single-page admin UI at /dashboard/ with 9 tabs:
  Kanban | Docs | Content | Metrics | Activity | Memory | Scheduler | Config | Settings

Security:
  - All HTTP endpoints require HTTP Basic Auth (admin only).
  - Agent writes to stores directly via Python tool calls — no HTTP.
  - Admin password is read from the DASHBOARD_PASSWORD secret.

Usage:
    Enable in config.json:
        "channels": { "dashboard": { "enabled": true, "host": "127.0.0.1", "port": 7433 } }
    Set password:
        antidote-secrets set DASHBOARD_PASSWORD your-password
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import tempfile
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# HTML template (embedded single-page app)
# ---------------------------------------------------------------------------

_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Antidote Dashboard</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0d1117;color:#c9d1d9;font-family:'Fira Code','Courier New',monospace;font-size:13px}
a{color:#00D26A;text-decoration:none}
nav{background:#161b22;border-bottom:1px solid #30363d;display:flex;align-items:center;padding:0 16px;height:48px;gap:4px;flex-wrap:wrap}
nav h1{color:#00D26A;font-size:15px;margin-right:16px;white-space:nowrap}
.tab-btn{background:none;border:none;color:#8b949e;cursor:pointer;font-family:inherit;font-size:12px;padding:6px 12px;border-radius:4px;transition:color .15s,background .15s}
.tab-btn:hover{color:#c9d1d9;background:#21262d}
.tab-btn.active{color:#00D26A;background:#21262d}
.ws-dot{width:8px;height:8px;border-radius:50%;background:#444;margin-left:auto;flex-shrink:0}
.ws-dot.on{background:#00D26A}
.panel{display:none;padding:16px;max-width:1400px}
.panel.active{display:block}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:14px;margin-bottom:12px}
h2{font-size:14px;color:#c9d1d9;margin-bottom:12px}
h3{font-size:12px;color:#8b949e;margin-bottom:8px;text-transform:uppercase;letter-spacing:.05em}
.btn{background:#21262d;border:1px solid #30363d;border-radius:6px;color:#c9d1d9;cursor:pointer;font-family:inherit;font-size:12px;padding:5px 12px;transition:background .15s}
.btn:hover{background:#30363d}
.btn-green{background:#006b35;border-color:#00D26A;color:#00D26A}
.btn-green:hover{background:#00D26A;color:#0d1117}
.btn-red{background:#4a1212;border-color:#f85149;color:#f85149}
.btn-red:hover{background:#f85149;color:#fff}
.btn-amber{background:#4a3200;border-color:#d29922;color:#d29922}
.btn-amber:hover{background:#d29922;color:#0d1117}
.btn-sm{padding:3px 8px;font-size:11px}
table{width:100%;border-collapse:collapse;font-size:12px}
th{color:#8b949e;text-align:left;padding:6px 8px;border-bottom:1px solid #21262d;white-space:nowrap}
td{padding:5px 8px;border-bottom:1px solid #21262d;vertical-align:top}
tr:hover td{background:#161b22}
.badge{border-radius:12px;padding:1px 7px;font-size:10px;font-weight:600;white-space:nowrap}
.badge-gray{background:#21262d;color:#8b949e}
.badge-blue{background:#1f3a5c;color:#58a6ff}
.badge-amber{background:#4a3200;color:#d29922}
.badge-purple{background:#2d1f6e;color:#a5a5ff}
.badge-green{background:#0d2818;color:#00D26A}
.badge-red{background:#4a1212;color:#f85149}
.badge-cyan{background:#0d2a2a;color:#39d0d0}
.badge-yellow{background:#3a2d00;color:#e3b341}
.kanban{display:flex;gap:12px;overflow-x:auto;padding-bottom:8px;min-height:300px}
.column{background:#161b22;border:1px solid #30363d;border-radius:8px;min-width:200px;flex:1;padding:10px;display:flex;flex-direction:column;gap:8px}
.column-header{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.08em;margin-bottom:4px;display:flex;justify-content:space-between;align-items:center}
.task-card{background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:10px;font-size:12px}
.task-card.proposed{border-left:3px solid #d29922}
.task-title{font-weight:600;margin-bottom:4px}
.task-meta{color:#8b949e;font-size:11px;margin-bottom:6px}
.task-actions{display:flex;gap:4px;flex-wrap:wrap}
.metrics-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;margin-bottom:16px}
.metric-card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:14px;cursor:pointer;transition:border-color .15s}
.metric-card:hover{border-color:#00D26A}
.metric-val{font-size:24px;font-weight:700;color:#c9d1d9}
.metric-unit{font-size:12px;color:#8b949e;margin-left:4px}
.trend-up{color:#00D26A}
.trend-down{color:#f85149}
.trend-flat{color:#8b949e}
.progress-bar{background:#21262d;border-radius:4px;height:4px;margin-top:8px}
.progress-fill{background:#00D26A;border-radius:4px;height:4px;max-width:100%}
.sparkline{margin-top:6px}
.content-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px}
.content-card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:10px;font-size:11px}
.content-icon{font-size:24px;margin-bottom:6px}
.content-name{font-weight:600;word-break:break-all;margin-bottom:4px}
.content-meta{color:#8b949e}
.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
select,input[type=text],input[type=number],input[type=date],textarea{background:#21262d;border:1px solid #30363d;border-radius:4px;color:#c9d1d9;font-family:inherit;font-size:12px;padding:5px 8px}
select:focus,input:focus,textarea:focus{outline:1px solid #00D26A}
label{color:#8b949e;font-size:11px;display:block;margin-bottom:3px}
.form-row{margin-bottom:10px}
.overlay{display:none;position:fixed;inset:0;background:rgba(0,0,0,.7);z-index:100;align-items:center;justify-content:center}
.overlay.open{display:flex}
.modal{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:20px;width:420px;max-width:95vw;max-height:90vh;overflow-y:auto}
.modal h2{margin-bottom:14px}
.modal-footer{display:flex;gap:8px;justify-content:flex-end;margin-top:14px}
</style>
</head>
<body>
<nav>
  <h1>&#9679; Antidote</h1>
  <button class="tab-btn active" onclick="showTab('kanban',this)">Kanban</button>
  <button class="tab-btn" onclick="showTab('docs',this)">Docs</button>
  <button class="tab-btn" onclick="showTab('content',this)">Content</button>
  <button class="tab-btn" onclick="showTab('metrics',this)">Metrics</button>
  <button class="tab-btn" onclick="showTab('activity',this)">Activity</button>
  <button class="tab-btn" onclick="showTab('memory',this)">Memory</button>
  <button class="tab-btn" onclick="showTab('scheduler',this)">Scheduler</button>
  <button class="tab-btn" onclick="showTab('config',this)">Config</button>
  <button class="tab-btn" onclick="showTab('settings',this)">Settings</button>
  <div class="ws-dot" id="wsDot" title="WebSocket"></div>
  <button class="btn btn-sm" onclick="logout()" style="margin-left:8px;border-color:#f85149;color:#f85149">Logout</button>
</nav>

<div id="panel-kanban" class="panel active">
  <div class="toolbar">
    <h2>Kanban Board</h2>
    <button class="btn btn-green" onclick="openTaskModal(null)">+ Add Task</button>
  </div>
  <div class="kanban" id="kanbanBoard"></div>
</div>

<div id="panel-docs" class="panel">
  <div class="toolbar">
    <h2>Knowledge Base</h2>
    <label class="btn" style="cursor:pointer">&#8679; Upload Document
      <input type="file" id="docUploadInput" style="display:none" onchange="uploadDoc(this)">
    </label>
  </div>
  <div class="card">
    <table><thead><tr><th>Filename</th><th>Chunks</th><th>Uploaded</th><th></th></tr></thead>
    <tbody id="docsBody"></tbody></table>
  </div>
</div>

<div id="panel-content" class="panel">
  <div class="toolbar">
    <h2>Content Library</h2>
    <select id="contentTypeFilter" onchange="loadContent()">
      <option value="">All types</option>
      <option value="image">Images</option>
      <option value="video">Videos</option>
      <option value="audio">Audio</option>
      <option value="document">Documents</option>
    </select>
    <label class="btn" style="cursor:pointer">&#8679; Upload
      <input type="file" id="contentUploadInput" style="display:none" onchange="openContentUploadModal(this)">
    </label>
  </div>
  <div class="content-grid" id="contentGrid"></div>
</div>

<div id="panel-metrics" class="panel">
  <div class="toolbar">
    <h2>Business Metrics</h2>
    <button class="btn btn-green" onclick="openMetricModal()">+ Define Metric</button>
  </div>
  <div class="metrics-grid" id="metricsGrid"></div>
  <div id="metricHistorySection" style="display:none" class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
      <h3 id="metricHistoryTitle">History</h3>
      <div style="display:flex;gap:8px;align-items:center">
        <button class="btn btn-green btn-sm" onclick="openAddReadingModal()">+ Add Reading</button>
        <button class="btn btn-sm" onclick="closeMetricHistory()">&#10005;</button>
      </div>
    </div>
    <table><thead><tr><th>Date/Time (SAST)</th><th>Value</th><th>By</th><th>Notes</th><th></th></tr></thead>
    <tbody id="metricHistoryBody"></tbody></table>
  </div>
</div>

<div id="panel-activity" class="panel">
  <div class="toolbar">
    <h2>Activity Log</h2>
    <select id="actorFilter" onchange="loadActivity()">
      <option value="">All actors</option>
      <option value="admin">admin</option>
      <option value="agent">agent</option>
      <option value="scheduler">scheduler</option>
    </select>
    <select id="eventTypeFilter" onchange="loadActivity()">
      <option value="">All events</option>
      <option value="tool_call">tool_call</option>
      <option value="message">message</option>
      <option value="task_create">task_create</option>
      <option value="task_update">task_update</option>
      <option value="task_delete">task_delete</option>
      <option value="metric_log">metric_log</option>
      <option value="doc_upload">doc_upload</option>
      <option value="doc_delete">doc_delete</option>
      <option value="content_upload">content_upload</option>
      <option value="content_delete">content_delete</option>
    </select>
    <input type="date" id="dateFilter" onchange="loadActivity()" title="Filter by date (SAST)">
    <button class="btn" onclick="clearActivityFilters()">Clear</button>
  </div>
  <div class="card">
    <table>
      <thead><tr><th>Time (SAST)</th><th>Actor</th><th>Event</th><th>Action</th><th>Resource</th><th>Details</th><th>OK</th></tr></thead>
      <tbody id="activityBody"></tbody>
    </table>
    <div style="margin-top:8px;display:flex;gap:8px">
      <button class="btn btn-sm" onclick="activityPage=Math.max(0,activityPage-1);loadActivity()">&#8592; Prev</button>
      <button class="btn btn-sm" onclick="activityPage++;loadActivity()">Next &#8594;</button>
      <span id="activityPageLabel" style="color:#8b949e;line-height:24px;font-size:11px"></span>
    </div>
  </div>
</div>

<div id="panel-memory" class="panel">
  <h2 style="margin-bottom:12px">Recent Messages</h2>
  <div class="card">
    <table><thead><tr><th>Time (SAST)</th><th>Actor</th><th>Message</th></tr></thead>
    <tbody id="memoryBody"></tbody></table>
  </div>
</div>

<div id="panel-scheduler" class="panel">
  <h2 style="margin-bottom:12px">Scheduled Jobs</h2>
  <div class="card">
    <table><thead><tr><th>ID</th><th>Cron</th><th>Next Run</th><th>Chat</th><th>Prompt</th></tr></thead>
    <tbody id="schedulerBody"></tbody></table>
  </div>
</div>

<div id="panel-config" class="panel">
  <h2 style="margin-bottom:12px">Configuration</h2>
  <div class="card">
    <pre id="configPre" style="font-size:11px;overflow-x:auto;white-space:pre-wrap;color:#8b949e"></pre>
  </div>
</div>

<div id="panel-settings" class="panel">
  <h2 style="margin-bottom:16px">Settings</h2>
  <div class="card" style="margin-bottom:12px">
    <h3 style="margin-bottom:12px">Agent</h3>
    <div class="form-row"><label>Agent Name</label><input type="text" id="settingName" style="width:100%;max-width:320px"></div>
    <div class="form-row"><label>AI Model (OpenRouter)</label><input type="text" id="settingModel" style="width:100%;max-width:400px" placeholder="e.g. anthropic/claude-sonnet-4.6"></div>
    <div class="form-row"><label>Max Context Memories</label><input type="number" id="settingMaxMem" style="width:100px" min="1" max="50"></div>
    <div class="form-row"><label>Shell Command Timeout (seconds)</label><input type="number" id="settingTimeout" style="width:100px" min="5" max="300"></div>
    <button class="btn btn-green" onclick="saveSettings()">Save Changes</button>
    <span id="settingsSavedMsg" style="color:#00D26A;margin-left:10px;display:none">Saved — restart the service to apply.</span>
  </div>
  <div class="card" style="margin-bottom:12px">
    <h3 style="margin-bottom:12px">Change Dashboard Password</h3>
    <div class="form-row"><label>New Password (min 6 chars)</label><input type="password" id="newPassword" style="width:100%;max-width:320px"></div>
    <div class="form-row"><label>Confirm Password</label><input type="password" id="confirmPassword" style="width:100%;max-width:320px"></div>
    <button class="btn btn-amber" onclick="changePassword()">Change Password</button>
    <span id="passwordSavedMsg" style="color:#00D26A;margin-left:10px;display:none">Password changed — takes effect immediately.</span>
  </div>
  <div class="card" style="border-color:#f85149">
    <h3 style="margin-bottom:8px;color:#f85149">Session</h3>
    <p style="color:#8b949e;font-size:11px;margin-bottom:10px">Logging out clears your browser credentials. In Chrome you may also need to close the tab.</p>
    <button class="btn btn-red" onclick="logout()">Logout</button>
  </div>
</div>

<!-- Task modal -->
<div class="overlay" id="taskOverlay">
  <div class="modal">
    <h2 id="taskModalTitle">Add Task</h2>
    <div class="form-row"><label>Title *</label><input type="text" id="taskTitle" style="width:100%"></div>
    <div class="form-row"><label>Description</label><textarea id="taskDesc" style="width:100%;height:80px"></textarea></div>
    <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
      <div><label>Status</label><select id="taskStatus" style="width:100%">
        <option value="backlog">Backlog</option><option value="todo">To Do</option>
        <option value="in_progress">In Progress</option><option value="review">Review</option>
        <option value="done">Done</option></select></div>
      <div><label>Priority</label><select id="taskPriority" style="width:100%">
        <option value="low">Low</option><option value="medium" selected>Medium</option>
        <option value="high">High</option><option value="urgent">Urgent</option></select></div>
    </div>
    <div class="form-row"><label>Due Date</label><input type="date" id="taskDue" style="width:100%"></div>
    <div class="modal-footer">
      <button class="btn" onclick="closeTaskModal()">Cancel</button>
      <button class="btn btn-green" onclick="saveTask()">Save</button>
    </div>
  </div>
</div>

<!-- Define metric modal -->
<div class="overlay" id="metricOverlay">
  <div class="modal">
    <h2>Define Metric</h2>
    <div class="form-row"><label>Name *</label><input type="text" id="metricName" style="width:100%"></div>
    <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
      <div><label>Category</label><select id="metricCategory" style="width:100%">
        <option>Revenue</option><option>Customers</option>
        <option>Marketing</option><option>Operations</option><option selected>Custom</option>
      </select></div>
      <div><label>Unit</label><input type="text" id="metricUnit" style="width:100%" placeholder="ZAR, users, %"></div>
    </div>
    <div class="form-row"><label>Target Value</label><input type="number" id="metricTarget" style="width:100%" placeholder="Optional"></div>
    <div class="form-row"><label>Description</label><textarea id="metricDesc" style="width:100%;height:60px"></textarea></div>
    <div class="modal-footer">
      <button class="btn" onclick="closeMetricModal()">Cancel</button>
      <button class="btn btn-green" onclick="defineMetric()">Define</button>
    </div>
  </div>
</div>

<!-- Add reading modal -->
<div class="overlay" id="readingOverlay">
  <div class="modal">
    <h2>Add Reading</h2>
    <div class="form-row"><label>Value *</label><input type="number" id="readingValue" style="width:100%" step="any"></div>
    <div class="form-row"><label>Notes</label><input type="text" id="readingNotes" style="width:100%"></div>
    <div class="modal-footer">
      <button class="btn" onclick="closeReadingModal()">Cancel</button>
      <button class="btn btn-green" onclick="addReading()">Save</button>
    </div>
  </div>
</div>

<!-- Content upload modal -->
<div class="overlay" id="contentUploadOverlay">
  <div class="modal">
    <h2>Upload Content</h2>
    <div class="form-row"><label>Description</label><input type="text" id="contentDesc" style="width:100%"></div>
    <div class="form-row"><label>Tags (comma-separated)</label><input type="text" id="contentTags" style="width:100%" placeholder="marketing, Q1, product"></div>
    <div class="modal-footer">
      <button class="btn" onclick="closeContentUploadModal()">Cancel</button>
      <button class="btn btn-green" onclick="doContentUpload()">Upload</button>
    </div>
  </div>
</div>

<script>
var currentTab='kanban',activeMetricId=null,editingTaskId=null,pendingContentFile=null,activityPage=0,ws=null;
var PAGE_SIZE=50;

function showTab(name,btn){
  document.querySelectorAll('.panel').forEach(function(p){p.classList.remove('active');});
  document.querySelectorAll('.tab-btn').forEach(function(b){b.classList.remove('active');});
  document.getElementById('panel-'+name).classList.add('active');
  if(btn)btn.classList.add('active');
  currentTab=name;
  if(name==='kanban')loadKanban();
  else if(name==='docs')loadDocs();
  else if(name==='content')loadContent();
  else if(name==='metrics')loadMetrics();
  else if(name==='activity')loadActivity();
  else if(name==='memory')loadMemory();
  else if(name==='scheduler')loadScheduler();
  else if(name==='config')loadConfig();
  else if(name==='settings')loadSettings();
}

function connectWS(){
  var proto=location.protocol==='https:'?'wss':'ws';
  try{ws=new WebSocket(proto+'://'+location.host+'/dashboard/ws');}catch(e){setTimeout(connectWS,10000);return;}
  ws.onopen=function(){document.getElementById('wsDot').classList.add('on');};
  ws.onerror=function(){};  // suppress console errors; onclose handles retry
  ws.onclose=function(){document.getElementById('wsDot').classList.remove('on');setTimeout(connectWS,10000);};
  ws.onmessage=function(e){
    try{
      var msg=JSON.parse(e.data);
      if((msg.type==='task_create'||msg.type==='task_update'||msg.type==='task_delete')&&currentTab==='kanban')loadKanban();
      if(msg.type==='metric_log'&&currentTab==='metrics')loadMetrics();
      if(msg.type==='content_upload'&&currentTab==='content')loadContent();
      if(msg.type==='doc_upload'&&currentTab==='docs')loadDocs();
      if(currentTab==='activity')loadActivity();
    }catch(ex){}
  };
}
connectWS();

function api(path,opts){
  return fetch('/dashboard/api'+path,opts||{}).then(function(r){
    if(!r.ok)return r.text().then(function(t){throw new Error(t);});
    var ct=r.headers.get('content-type')||'';
    return ct.indexOf('json')>=0?r.json():r.text();
  });
}

/* --- KANBAN --- */
var COL_META={backlog:{label:'Backlog',color:'#8b949e'},todo:{label:'To Do',color:'#58a6ff'},in_progress:{label:'In Progress',color:'#d29922'},review:{label:'Review',color:'#a5a5ff'},done:{label:'Done',color:'#00D26A'}};
var PRIO_COLORS={low:'gray',medium:'blue',high:'amber',urgent:'red'};

function loadKanban(){
  api('/tasks').then(function(tasks){
    tasks=tasks||[];
    var board=document.getElementById('kanbanBoard');
    board.innerHTML='';
    Object.keys(COL_META).forEach(function(status){
      var meta=COL_META[status];
      var col=document.createElement('div');
      col.className='column';
      var colTasks=tasks.filter(function(t){return t.status===status;});
      var html='<div class="column-header"><span style="color:'+meta.color+'">'+meta.label+'</span><span style="color:#8b949e">'+colTasks.length+'</span></div>';
      colTasks.forEach(function(t){
        var prioColor=PRIO_COLORS[t.priority]||'gray';
        var proposed=t.agent_proposed?' proposed':'';
        var dueHtml=t.due_date?'<div class="task-meta">Due: '+esc(t.due_date)+'</div>':'';
        var descHtml=t.description?'<div class="task-meta" style="margin-bottom:4px">'+esc(t.description.substring(0,80))+'</div>':'';
        var statusOpts=Object.keys(COL_META).map(function(s){return '<option value="'+s+'"'+(s===t.status?' selected':'')+'>'+COL_META[s].label+'</option>';}).join('');
        var proposalHtml=t.agent_proposed
          ?'<div style="color:#d29922;font-size:10px;margin-bottom:4px">&#9679; Agent proposal &rarr; '+(t.proposed_status||'?')+'</div><div class="task-actions"><button class="btn btn-green btn-sm" onclick="approveTask('+t.id+')">Approve</button><button class="btn btn-red btn-sm" onclick="rejectTask('+t.id+')">Reject</button></div>'
          :'<div class="task-actions"><button class="btn btn-sm" onclick="editTask('+t.id+')">Edit</button><select class="btn btn-sm" style="padding:2px 4px" onchange="changeStatus('+t.id+',this.value)">'+statusOpts+'</select><button class="btn btn-red btn-sm" onclick="deleteTask('+t.id+')">&#215;</button></div>';
        html+='<div class="task-card'+proposed+'"><div class="task-title">'+esc(t.title)+'</div><div style="margin-bottom:4px"><span class="badge badge-'+prioColor+'">'+esc(t.priority)+'</span></div>'+dueHtml+descHtml+proposalHtml+'</div>';
      });
      col.innerHTML=html;
      board.appendChild(col);
    });
  }).catch(function(){});
}

function openTaskModal(id){
  editingTaskId=id;
  document.getElementById('taskTitle').value='';
  document.getElementById('taskDesc').value='';
  document.getElementById('taskStatus').value='backlog';
  document.getElementById('taskPriority').value='medium';
  document.getElementById('taskDue').value='';
  document.getElementById('taskModalTitle').textContent=id?'Edit Task':'Add Task';
  document.getElementById('taskOverlay').classList.add('open');
}
function closeTaskModal(){document.getElementById('taskOverlay').classList.remove('open');}

function editTask(id){
  api('/tasks/'+id).then(function(t){
    if(!t)return;
    editingTaskId=id;
    document.getElementById('taskTitle').value=t.title||'';
    document.getElementById('taskDesc').value=t.description||'';
    document.getElementById('taskStatus').value=t.status||'backlog';
    document.getElementById('taskPriority').value=t.priority||'medium';
    document.getElementById('taskDue').value=t.due_date||'';
    document.getElementById('taskModalTitle').textContent='Edit Task';
    document.getElementById('taskOverlay').classList.add('open');
  }).catch(function(){});
}

function saveTask(){
  var title=document.getElementById('taskTitle').value.trim();
  if(!title){alert('Title is required');return;}
  var body={title:title,description:document.getElementById('taskDesc').value,status:document.getElementById('taskStatus').value,priority:document.getElementById('taskPriority').value,due_date:document.getElementById('taskDue').value||null};
  var p=editingTaskId
    ?api('/tasks/'+editingTaskId,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
    :api('/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  p.then(function(){closeTaskModal();loadKanban();}).catch(function(e){alert('Error: '+e.message);});
}

function changeStatus(id,status){
  api('/tasks/'+id+'/status',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:status})}).then(function(){loadKanban();}).catch(function(e){alert(e.message);});
}
function deleteTask(id){
  if(!confirm('Delete this task?'))return;
  api('/tasks/'+id,{method:'DELETE'}).then(function(){loadKanban();}).catch(function(e){alert(e.message);});
}
function approveTask(id){
  api('/tasks/'+id+'/approve',{method:'POST'}).then(function(){loadKanban();}).catch(function(e){alert(e.message);});
}
function rejectTask(id){
  api('/tasks/'+id+'/reject',{method:'POST'}).then(function(){loadKanban();}).catch(function(e){alert(e.message);});
}

/* --- DOCS --- */
function loadDocs(){
  api('/docs').then(function(docs){
    docs=docs||[];
    var tbody=document.getElementById('docsBody');
    tbody.innerHTML=docs.length?docs.map(function(d){return '<tr><td>'+esc(d.filename)+'</td><td>'+d.chunk_count+'</td><td>'+esc(d.uploaded_at||'')+'</td><td><button class="btn btn-red btn-sm" onclick="deleteDoc(\''+esc(d.filename)+'\')">Delete</button></td></tr>';}).join(''):'<tr><td colspan="4" style="color:#8b949e">No documents yet.</td></tr>';
  }).catch(function(){});
}
function uploadDoc(input){
  var file=input.files[0];if(!file)return;
  var fd=new FormData();fd.append('file',file);
  api('/docs/upload',{method:'POST',body:fd}).then(function(){input.value='';loadDocs();}).catch(function(e){alert('Upload failed: '+e.message);});
}
function deleteDoc(filename){
  if(!confirm('Delete document \''+filename+'\'? This removes all chunks.'))return;
  api('/docs/'+encodeURIComponent(filename),{method:'DELETE'}).then(function(){loadDocs();}).catch(function(e){alert(e.message);});
}

/* --- CONTENT --- */
var FILE_ICONS={image:'&#128444;',video:'&#127910;',audio:'&#127925;',document:'&#128196;'};
function loadContent(){
  var ftype=document.getElementById('contentTypeFilter').value;
  var path=ftype?'/content?type='+ftype:'/content';
  api(path).then(function(items){
    items=items||[];
    var grid=document.getElementById('contentGrid');
    grid.innerHTML=items.length?items.map(function(i){
      var icon=FILE_ICONS[i.file_type]||'&#128196;';
      var name=i.original_name.length>30?i.original_name.substring(0,28)+'...':i.original_name;
      return '<div class="content-card"><div class="content-icon">'+icon+'</div><div class="content-name" title="'+esc(i.original_name)+'">'+esc(name)+'</div><div class="content-meta">'+formatBytes(i.file_size_bytes)+'</div><div class="content-meta">'+esc(i.uploaded_by)+' &middot; '+esc((i.uploaded_at||'').substring(0,16))+'</div>'+(i.tags?'<div class="content-meta" style="margin-top:4px">'+esc(i.tags)+'</div>':'')+'<div style="margin-top:8px;display:flex;gap:4px"><a class="btn btn-sm" href="/dashboard/api/content/'+i.id+'/download" download="'+esc(i.original_name)+'">&#8681;</a><button class="btn btn-red btn-sm" onclick="deleteContent('+i.id+')">&#215;</button></div></div>';
    }).join(''):'<div style="color:#8b949e">No content yet.</div>';
  }).catch(function(){});
}
function openContentUploadModal(input){
  pendingContentFile=input.files[0];
  if(!pendingContentFile)return;
  document.getElementById('contentDesc').value='';
  document.getElementById('contentTags').value='';
  document.getElementById('contentUploadOverlay').classList.add('open');
}
function closeContentUploadModal(){
  document.getElementById('contentUploadOverlay').classList.remove('open');
  document.getElementById('contentUploadInput').value='';
  pendingContentFile=null;
}
function doContentUpload(){
  if(!pendingContentFile)return;
  var fd=new FormData();
  fd.append('file',pendingContentFile);
  fd.append('description',document.getElementById('contentDesc').value);
  fd.append('tags',document.getElementById('contentTags').value);
  api('/content/upload',{method:'POST',body:fd}).then(function(){closeContentUploadModal();loadContent();}).catch(function(e){alert('Upload failed: '+e.message);});
}
function deleteContent(id){
  if(!confirm('Delete this file?'))return;
  api('/content/'+id,{method:'DELETE'}).then(function(){loadContent();}).catch(function(e){alert(e.message);});
}

/* --- METRICS --- */
function buildSparkline(values){
  if(!values||values.length<2)return'';
  var W=100,H=30,pad=2;
  var max=Math.max.apply(null,values),min=Math.min.apply(null,values);
  var range=max-min||1;
  var pts=values.map(function(v,i){
    var x=pad+(i/(values.length-1))*(W-2*pad);
    var y=pad+(1-(v-min)/range)*(H-2*pad);
    return x.toFixed(1)+','+y.toFixed(1);
  }).join(' ');
  return '<svg width="'+W+'" height="'+H+'" viewBox="0 0 '+W+' '+H+'"><polyline points="'+pts+'" fill="none" stroke="#00D26A" stroke-width="1.5"/></svg>';
}

function loadMetrics(){
  api('/metrics').then(function(metrics){
    metrics=metrics||[];
    var grid=document.getElementById('metricsGrid');
    var TSYM={up:'&#9650;',down:'&#9660;',flat:'&mdash;'};
    var TCLS={up:'trend-up',down:'trend-down',flat:'trend-flat'};
    grid.innerHTML=metrics.length?metrics.map(function(m){
      var val=m.latest_value!==null?m.latest_value:'&mdash;';
      var tSym=TSYM[m.trend]||'&mdash;';
      var tCls=TCLS[m.trend]||'trend-flat';
      var pct=m.pct_of_target!==null?m.pct_of_target:null;
      var spark=buildSparkline(m.sparkline||[]);
      return '<div class="metric-card" onclick="showMetricHistory('+m.id+',\''+esc(m.name)+'\')">'
        +'<div style="display:flex;justify-content:space-between;align-items:flex-start"><div>'
        +'<div style="font-size:10px;color:#8b949e;margin-bottom:4px">'+esc(m.category)+'</div>'
        +'<div style="font-weight:700;margin-bottom:4px">'+esc(m.name)+'</div></div>'
        +'<span class="'+tCls+'" style="font-size:16px">'+tSym+'</span></div>'
        +'<div><span class="metric-val">'+val+'</span><span class="metric-unit">'+esc(m.unit)+'</span></div>'
        +(pct!==null?'<div class="progress-bar"><div class="progress-fill" style="width:'+Math.min(pct,100)+'%"></div></div><div style="font-size:10px;color:#8b949e;margin-top:3px">'+pct+'% of target</div>':'')
        +(spark?'<div class="sparkline">'+spark+'</div>':'')
        +'<div style="margin-top:8px;display:flex;gap:4px"><button class="btn btn-red btn-sm" onclick="event.stopPropagation();deleteMetric('+m.id+')">Delete</button></div>'
        +'</div>';
    }).join(''):'<div style="color:#8b949e">No metrics defined. Click &quot;+ Define Metric&quot;.</div>';
  }).catch(function(){});
}

function showMetricHistory(id,name){
  activeMetricId=id;
  document.getElementById('metricHistoryTitle').textContent=name+' \u2014 History';
  document.getElementById('metricHistorySection').style.display='block';
  api('/metrics/'+id+'/history').then(function(rows){
    rows=rows||[];
    var tbody=document.getElementById('metricHistoryBody');
    var rev=rows.slice().reverse();
    tbody.innerHTML=rev.length?rev.map(function(r){
      return '<tr><td>'+esc(r.recorded_at)+'</td><td>'+r.value+'</td><td>'+esc(r.recorded_by)+'</td><td>'+esc(r.notes||'')+'</td><td><button class="btn btn-red btn-sm" onclick="deleteReading('+r.id+')">&#215;</button></td></tr>';
    }).join(''):'<tr><td colspan="5" style="color:#8b949e">No readings yet.</td></tr>';
  }).catch(function(){});
}
function closeMetricHistory(){activeMetricId=null;document.getElementById('metricHistorySection').style.display='none';}
function openMetricModal(){document.getElementById('metricOverlay').classList.add('open');}
function closeMetricModal(){document.getElementById('metricOverlay').classList.remove('open');}
function defineMetric(){
  var name=document.getElementById('metricName').value.trim();
  if(!name){alert('Name is required');return;}
  var body={name:name,category:document.getElementById('metricCategory').value,unit:document.getElementById('metricUnit').value,description:document.getElementById('metricDesc').value,target_value:document.getElementById('metricTarget').value?parseFloat(document.getElementById('metricTarget').value):null};
  api('/metrics/definitions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(){closeMetricModal();loadMetrics();}).catch(function(e){alert('Error: '+e.message);});
}
function deleteMetric(id){
  if(!confirm('Delete this metric and ALL its readings?'))return;
  api('/metrics/definitions/'+id,{method:'DELETE'}).then(function(){closeMetricHistory();loadMetrics();}).catch(function(e){alert(e.message);});
}
function openAddReadingModal(){document.getElementById('readingOverlay').classList.add('open');}
function closeReadingModal(){document.getElementById('readingOverlay').classList.remove('open');}
function addReading(){
  var val=document.getElementById('readingValue').value;
  if(val===''){alert('Value is required');return;}
  var body={value:parseFloat(val),notes:document.getElementById('readingNotes').value};
  api('/metrics/'+activeMetricId+'/readings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(){closeReadingModal();showMetricHistory(activeMetricId,document.getElementById('metricHistoryTitle').textContent.split(' \u2014')[0]);loadMetrics();}).catch(function(e){alert('Error: '+e.message);});
}
function deleteReading(id){
  if(!confirm('Delete this reading?'))return;
  api('/metrics/readings/'+id,{method:'DELETE'}).then(function(){showMetricHistory(activeMetricId,document.getElementById('metricHistoryTitle').textContent.split(' \u2014')[0]);}).catch(function(e){alert(e.message);});
}

/* --- ACTIVITY --- */
function loadActivity(){
  var actor=document.getElementById('actorFilter').value;
  var evt=document.getElementById('eventTypeFilter').value;
  var date=document.getElementById('dateFilter').value;
  var path='/activity?limit='+PAGE_SIZE+'&offset='+(activityPage*PAGE_SIZE);
  if(actor)path+='&actor='+actor;
  if(evt)path+='&event_type='+evt;
  if(date)path+='&date='+date;
  api(path).then(function(rows){
    rows=rows||[];
    var tbody=document.getElementById('activityBody');
    tbody.innerHTML=rows.length?rows.map(function(r){
      var aCls=r.actor==='admin'?'badge-cyan':r.actor==='agent'?'badge-green':'badge-yellow';
      var det='';try{var d=JSON.parse(r.details);det=JSON.stringify(d).substring(0,60);}catch(ex){det=(r.details||'').substring(0,60);}
      return '<tr><td style="white-space:nowrap">'+esc(r.ts_sast)+'</td><td><span class="badge '+aCls+'">'+esc(r.actor)+'</span></td><td><span class="badge badge-gray">'+esc(r.event_type)+'</span></td><td>'+esc(r.action)+'</td><td>'+esc(r.resource_type)+(r.resource_id?' #'+esc(r.resource_id):'')+'</td><td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="'+esc(det)+'">'+esc(det)+'</td><td>'+(r.success?'&#10003;':'<span style="color:#f85149">&#10007;</span>')+'</td></tr>';
    }).join(''):'<tr><td colspan="7" style="color:#8b949e">No activity yet.</td></tr>';
    document.getElementById('activityPageLabel').textContent='Page '+(activityPage+1);
  }).catch(function(){});
}
function clearActivityFilters(){
  document.getElementById('actorFilter').value='';
  document.getElementById('eventTypeFilter').value='';
  document.getElementById('dateFilter').value='';
  activityPage=0;loadActivity();
}

/* --- MEMORY --- */
function loadMemory(){
  api('/memory').then(function(rows){
    rows=rows||[];
    var tbody=document.getElementById('memoryBody');
    tbody.innerHTML=rows.length?rows.map(function(r){
      var actor=r.actor||r.role||'';
      var aCls=actor==='user'?'badge-blue':'badge-green';
      var content=r.action||r.details||r.content||'';
      return '<tr><td style="white-space:nowrap">'+esc(r.ts_sast||r.created_at||'')+'</td><td><span class="badge '+aCls+'">'+esc(actor)+'</span></td><td>'+esc(content.substring(0,120))+'</td></tr>';
    }).join(''):'<tr><td colspan="3" style="color:#8b949e">No messages yet.</td></tr>';
  }).catch(function(){});
}

/* --- SCHEDULER --- */
function loadScheduler(){
  api('/scheduler').then(function(jobs){
    jobs=jobs||[];
    var tbody=document.getElementById('schedulerBody');
    tbody.innerHTML=jobs.length?jobs.map(function(j){
      return '<tr><td>'+esc(j.id)+'</td><td><code>'+esc(j.cron)+'</code></td><td>'+esc(j.next_run||'')+'</td><td>'+esc(j.chat_id||'')+'</td><td>'+esc((j.prompt||'').substring(0,80))+'</td></tr>';
    }).join(''):'<tr><td colspan="5" style="color:#8b949e">No scheduled jobs.</td></tr>';
  }).catch(function(){});
}

/* --- CONFIG --- */
function loadConfig(){
  api('/config').then(function(cfg){
    document.getElementById('configPre').textContent=JSON.stringify(cfg,null,2);
  }).catch(function(){});
}

/* --- SETTINGS --- */
function loadSettings(){
  api('/settings').then(function(s){
    document.getElementById('settingName').value=s.name||'';
    document.getElementById('settingModel').value=s.model||'';
    document.getElementById('settingMaxMem').value=s.max_context_memories||10;
    document.getElementById('settingTimeout').value=s.command_timeout||60;
  }).catch(function(){});
}
function saveSettings(){
  var body={
    name:document.getElementById('settingName').value.trim(),
    model:document.getElementById('settingModel').value.trim(),
    max_context_memories:parseInt(document.getElementById('settingMaxMem').value)||10,
    command_timeout:parseInt(document.getElementById('settingTimeout').value)||60
  };
  api('/settings',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(){
    var msg=document.getElementById('settingsSavedMsg');
    msg.style.display='inline';setTimeout(function(){msg.style.display='none';},4000);
  }).catch(function(e){alert('Error: '+e.message);});
}
function changePassword(){
  var p1=document.getElementById('newPassword').value;
  var p2=document.getElementById('confirmPassword').value;
  if(p1.length<6){alert('Password must be at least 6 characters.');return;}
  if(p1!==p2){alert('Passwords do not match.');return;}
  api('/change-password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:p1})}).then(function(){
    document.getElementById('newPassword').value='';
    document.getElementById('confirmPassword').value='';
    var msg=document.getElementById('passwordSavedMsg');
    msg.style.display='inline';setTimeout(function(){msg.style.display='none';},4000);
  }).catch(function(e){alert('Error: '+e.message);});
}
function logout(){
  // Navigate directly — server returns 401 which prompts browser to clear credentials
  window.location.href='/dashboard/logout';
}

/* --- Helpers --- */
function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function formatBytes(b){if(b<1024)return b+' B';if(b<1048576)return (b/1024).toFixed(1)+' KB';return (b/1048576).toFixed(1)+' MB';}

loadKanban();
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Dashboard class
# ---------------------------------------------------------------------------

class WebDashboard:
    """FastAPI-based web admin dashboard."""

    def __init__(self, config: Any) -> None:
        self._config = config
        self._memory = None
        self._scheduler = None
        self._task_store = None
        self._media_store = None
        self._metrics_store = None
        self._activity_log = None
        self._doc_store = None
        self._app = None
        self._server = None
        self._ws_clients: list[Any] = []

    def attach(
        self,
        *,
        memory=None,
        scheduler=None,
        task_store=None,
        media_store=None,
        metrics_store=None,
        activity_log=None,
        doc_store=None,
    ) -> None:
        self._memory = memory
        self._scheduler = scheduler
        self._task_store = task_store
        self._media_store = media_store
        self._metrics_store = metrics_store
        self._activity_log = activity_log
        self._doc_store = doc_store

    # ------------------------------------------------------------------
    # Callbacks for AgentLoop / TelegramChannel integration
    # ------------------------------------------------------------------

    def record_message(self, role: str, text: str, chat_id: str = "") -> None:
        """Log a user/assistant message to ActivityLog and broadcast via WS."""
        if self._activity_log is not None:
            try:
                loop = asyncio.get_event_loop()
                loop.create_task(
                    self._activity_log.log(
                        event_type="message",
                        actor="agent" if role == "assistant" else "admin",
                        action="message",
                        resource_type="chat",
                        resource_id=chat_id,
                        details=text[:300],
                    )
                )
            except RuntimeError:
                pass
        self._broadcast({"type": "message", "role": role, "chat_id": chat_id})

    def record_tool_call(self, tool_name: str, success: bool) -> None:
        """Broadcast a tool_call event via WebSocket."""
        self._broadcast({"type": "tool_call", "tool": tool_name, "success": success})

    def _broadcast(self, data: dict) -> None:
        payload = json.dumps(data)
        dead: list[Any] = []
        for wsc in list(self._ws_clients):
            try:
                asyncio.get_event_loop().create_task(wsc.send_text(payload))
            except Exception:
                dead.append(wsc)
        for wsc in dead:
            try:
                self._ws_clients.remove(wsc)
            except ValueError:
                pass

    # ------------------------------------------------------------------
    # Server lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        dash_cfg = self._config.get("channels", {})
        if hasattr(dash_cfg, "to_dict"):
            dash_cfg = dash_cfg.to_dict()
        dash_cfg = (dash_cfg or {}).get("dashboard", {})
        if hasattr(dash_cfg, "to_dict"):
            dash_cfg = dash_cfg.to_dict()
        dash_cfg = dash_cfg or {}

        if not dash_cfg.get("enabled", False):
            logger.info("Web dashboard disabled (set channels.dashboard.enabled=true to enable)")
            return

        host = dash_cfg.get("host", "127.0.0.1")
        port = int(dash_cfg.get("port", 7433))

        self._build_app()

        import uvicorn
        uconfig = uvicorn.Config(
            app=self._app,
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(uconfig)
        asyncio.get_event_loop().create_task(self._server.serve())
        logger.info("Web dashboard: http://%s:%d/dashboard/", host, port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True

    # ------------------------------------------------------------------
    # FastAPI app builder
    # ------------------------------------------------------------------

    def _build_app(self) -> None:
        try:
            from fastapi import (
                FastAPI, Depends, HTTPException,
                UploadFile, File, Form,
                WebSocket, WebSocketDisconnect,
            )
            from fastapi.responses import HTMLResponse, Response
            from fastapi.security import HTTPBasic, HTTPBasicCredentials
        except ImportError as exc:
            raise RuntimeError("fastapi and uvicorn are required for the web dashboard") from exc

        app = FastAPI(title="Antidote Dashboard", docs_url=None, redoc_url=None)
        security = HTTPBasic()

        def _check_auth(credentials: HTTPBasicCredentials = Depends(security)):
            admin_user = "antidote"
            admin_pass = self._config.get_secret("DASHBOARD_PASSWORD") or "antidote"
            ok_user = secrets.compare_digest(credentials.username.encode(), admin_user.encode())
            ok_pass = secrets.compare_digest(credentials.password.encode(), admin_pass.encode())
            if not (ok_user and ok_pass):
                raise HTTPException(
                    status_code=401, detail="Unauthorized",
                    headers={"WWW-Authenticate": "Basic"},
                )
            return credentials.username

        @app.get("/dashboard/", response_class=HTMLResponse)
        async def dashboard_ui(_user=Depends(_check_auth)):
            return HTMLResponse(_HTML)

        @app.websocket("/dashboard/ws")
        async def ws_endpoint(websocket: WebSocket):
            await websocket.accept()
            self._ws_clients.append(websocket)
            try:
                while True:
                    try:
                        await asyncio.wait_for(websocket.receive_text(), timeout=30)
                    except asyncio.TimeoutError:
                        continue  # keep-alive; normal when client is silent
            except WebSocketDisconnect:
                pass
            finally:
                try:
                    self._ws_clients.remove(websocket)
                except ValueError:
                    pass

        # =============================================================
        # ACTIVITY
        # =============================================================
        @app.get("/dashboard/api/activity")
        async def get_activity(
            limit: int = 100, offset: int = 0,
            actor: str = "", event_type: str = "", date: str = "",
            _user=Depends(_check_auth),
        ):
            if self._activity_log is None:
                return []
            return await self._activity_log.query(
                limit=limit, offset=offset,
                actor_filter=actor or None,
                event_type_filter=event_type or None,
                date_filter=date or None,
            )

        @app.get("/dashboard/api/memory")
        async def get_memory(_user=Depends(_check_auth)):
            if self._activity_log is not None:
                return await self._activity_log.get_recent_messages(limit=100)
            return []

        # =============================================================
        # TASKS (Kanban)
        # =============================================================
        @app.get("/dashboard/api/tasks")
        async def list_tasks(status: str = "", _user=Depends(_check_auth)):
            if self._task_store is None:
                return []
            return await self._task_store.list_all(status_filter=status or None)

        @app.get("/dashboard/api/tasks/{task_id}")
        async def get_task(task_id: int, _user=Depends(_check_auth)):
            if self._task_store is None:
                raise HTTPException(503, "Task store not available")
            t = await self._task_store.get_by_id(task_id)
            if not t:
                raise HTTPException(404, "Task not found")
            return t

        @app.post("/dashboard/api/tasks", status_code=201)
        async def create_task(body: dict, _user=Depends(_check_auth)):
            if self._task_store is None:
                raise HTTPException(503, "Task store not available")
            task_id = await self._task_store.create(
                title=body.get("title", ""),
                description=body.get("description", ""),
                status=body.get("status", "backlog"),
                priority=body.get("priority", "medium"),
                created_by="admin",
                due_date=body.get("due_date"),
                agent_proposed=False,
            )
            if self._activity_log:
                await self._activity_log.log(
                    "task_create", "admin", "create_task", "task", str(task_id),
                    json.dumps({"title": body.get("title")}),
                )
            self._broadcast({"type": "task_create", "id": task_id})
            return {"id": task_id}

        @app.patch("/dashboard/api/tasks/{task_id}")
        async def update_task(task_id: int, body: dict, _user=Depends(_check_auth)):
            if self._task_store is None:
                raise HTTPException(503, "Task store not available")
            ok = await self._task_store.update(
                task_id,
                title=body.get("title"),
                description=body.get("description"),
                priority=body.get("priority"),
                due_date=body.get("due_date"),
            )
            if not ok:
                raise HTTPException(404, "Task not found")
            if self._activity_log:
                await self._activity_log.log("task_update", "admin", "update_task",
                                             "task", str(task_id))
            self._broadcast({"type": "task_update", "id": task_id})
            return {"ok": True}

        @app.delete("/dashboard/api/tasks/{task_id}")
        async def delete_task(task_id: int, _user=Depends(_check_auth)):
            if self._task_store is None:
                raise HTTPException(503, "Task store not available")
            ok = await self._task_store.delete(task_id)
            if not ok:
                raise HTTPException(404, "Task not found")
            if self._activity_log:
                await self._activity_log.log("task_delete", "admin", "delete_task",
                                             "task", str(task_id))
            self._broadcast({"type": "task_delete", "id": task_id})
            return {"ok": True}

        @app.patch("/dashboard/api/tasks/{task_id}/status")
        async def update_task_status(task_id: int, body: dict, _user=Depends(_check_auth)):
            if self._task_store is None:
                raise HTTPException(503, "Task store not available")
            ok = await self._task_store.update_status(
                task_id, body.get("status", ""), actor="admin"
            )
            if not ok:
                raise HTTPException(400, "Invalid status or task not found")
            if self._activity_log:
                await self._activity_log.log("task_update", "admin", "update_status",
                                             "task", str(task_id),
                                             json.dumps({"status": body.get("status")}))
            self._broadcast({"type": "task_update", "id": task_id})
            return {"ok": True}

        @app.post("/dashboard/api/tasks/{task_id}/approve")
        async def approve_task(task_id: int, _user=Depends(_check_auth)):
            if self._task_store is None:
                raise HTTPException(503, "Task store not available")
            ok = await self._task_store.approve_proposal(task_id)
            if not ok:
                raise HTTPException(404, "No pending proposal found")
            if self._activity_log:
                await self._activity_log.log("task_update", "admin", "approve_proposal",
                                             "task", str(task_id))
            self._broadcast({"type": "task_update", "id": task_id})
            return {"ok": True}

        @app.post("/dashboard/api/tasks/{task_id}/reject")
        async def reject_task(task_id: int, _user=Depends(_check_auth)):
            if self._task_store is None:
                raise HTTPException(503, "Task store not available")
            ok = await self._task_store.reject_proposal(task_id)
            if not ok:
                raise HTTPException(404, "No pending proposal found")
            if self._activity_log:
                await self._activity_log.log("task_update", "admin", "reject_proposal",
                                             "task", str(task_id))
            self._broadcast({"type": "task_update", "id": task_id})
            return {"ok": True}

        # =============================================================
        # DOCS
        # =============================================================
        @app.get("/dashboard/api/docs")
        async def list_docs(_user=Depends(_check_auth)):
            if self._doc_store is None:
                return []
            try:
                import aiosqlite as _aiosqlite
                async with _aiosqlite.connect(self._doc_store._db_path) as db:
                    db.row_factory = _aiosqlite.Row
                    async with db.execute(
                        "SELECT filename, COUNT(*) AS chunk_count, "
                        "MIN(created_at) AS uploaded_at "
                        "FROM documents GROUP BY filename ORDER BY uploaded_at DESC"
                    ) as cur:
                        rows = await cur.fetchall()
                return [dict(r) for r in rows]
            except Exception as exc:
                logger.warning("list_docs error: %s", exc)
                return []

        @app.post("/dashboard/api/docs/upload", status_code=201)
        async def upload_doc(file: UploadFile = File(...), _user=Depends(_check_auth)):
            if self._doc_store is None:
                raise HTTPException(503, "Doc store not available")
            content = await file.read()
            suffix = os.path.splitext(file.filename or "upload.bin")[1] or ".bin"
            fd, tmp_path = tempfile.mkstemp(suffix=suffix, prefix="antidote_doc_")
            os.close(fd)
            try:
                with open(tmp_path, "wb") as fh:
                    fh.write(content)
                n = await self._doc_store.ingest(tmp_path)
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            if self._activity_log:
                await self._activity_log.log(
                    "doc_upload", "admin", "upload_doc", "document",
                    file.filename or "", json.dumps({"chunks": n}),
                )
            self._broadcast({"type": "doc_upload"})
            return {"chunks": n, "filename": file.filename}

        @app.delete("/dashboard/api/docs/{filename}")
        async def delete_doc(filename: str, _user=Depends(_check_auth)):
            if self._doc_store is None:
                raise HTTPException(503, "Doc store not available")
            try:
                await self._doc_store.delete_document(filename)
            except Exception as exc:
                raise HTTPException(400, str(exc))
            if self._activity_log:
                await self._activity_log.log("doc_delete", "admin", "delete_doc",
                                             "document", filename)
            return {"ok": True}

        # =============================================================
        # CONTENT (Media)
        # =============================================================
        @app.get("/dashboard/api/content")
        async def list_content(type: str = "", _user=Depends(_check_auth)):
            if self._media_store is None:
                return []
            return await self._media_store.list_all(file_type_filter=type or None)

        @app.post("/dashboard/api/content/upload", status_code=201)
        async def upload_content(
            file: UploadFile = File(...),
            description: str = Form(""),
            tags: str = Form(""),
            _user=Depends(_check_auth),
        ):
            if self._media_store is None:
                raise HTTPException(503, "Media store not available")
            content = await file.read()
            item = await self._media_store.save_file(
                file_bytes=content,
                original_name=file.filename or "upload",
                mime_type=file.content_type or "",
                uploaded_by="admin",
                description=description,
                tags=tags,
            )
            if self._activity_log:
                await self._activity_log.log(
                    "content_upload", "admin", "upload_content", "media", str(item["id"]),
                    json.dumps({"name": file.filename, "type": item["file_type"]}),
                )
            self._broadcast({"type": "content_upload", "id": item["id"]})
            return item

        @app.get("/dashboard/api/content/{media_id}/download")
        async def download_content(media_id: int, _user=Depends(_check_auth)):
            if self._media_store is None:
                raise HTTPException(503, "Media store not available")
            result = await self._media_store.get_file_bytes(media_id)
            if result is None:
                raise HTTPException(404, "File not found")
            data, mime = result
            item = await self._media_store.get_by_id(media_id)
            fname = item["original_name"] if item else f"file_{media_id}"
            return Response(
                content=data,
                media_type=mime or "application/octet-stream",
                headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )

        @app.delete("/dashboard/api/content/{media_id}")
        async def delete_content(media_id: int, _user=Depends(_check_auth)):
            if self._media_store is None:
                raise HTTPException(503, "Media store not available")
            item = await self._media_store.get_by_id(media_id)
            ok = await self._media_store.delete_by_id(media_id)
            if not ok:
                raise HTTPException(404, "File not found")
            if self._activity_log:
                await self._activity_log.log(
                    "content_delete", "admin", "delete_content", "media", str(media_id),
                    json.dumps({"name": item.get("original_name") if item else ""}),
                )
            return {"ok": True}

        # =============================================================
        # METRICS
        # =============================================================
        @app.get("/dashboard/api/metrics")
        async def get_metrics(_user=Depends(_check_auth)):
            if self._metrics_store is None:
                return []
            return await self._metrics_store.get_latest_all()

        @app.get("/dashboard/api/metrics/definitions")
        async def list_metric_defs(_user=Depends(_check_auth)):
            if self._metrics_store is None:
                return []
            return await self._metrics_store.list_definitions()

        @app.post("/dashboard/api/metrics/definitions", status_code=201)
        async def define_metric(body: dict, _user=Depends(_check_auth)):
            if self._metrics_store is None:
                raise HTTPException(503, "Metrics store not available")
            mid = await self._metrics_store.define_metric(
                name=body.get("name", ""),
                category=body.get("category", "Custom"),
                unit=body.get("unit", ""),
                description=body.get("description", ""),
                target_value=body.get("target_value"),
            )
            if not mid:
                raise HTTPException(400, "Failed to create metric (name may already exist)")
            if self._activity_log:
                await self._activity_log.log(
                    "metric_log", "admin", "define_metric", "metric", str(mid),
                    json.dumps({"name": body.get("name")}),
                )
            return {"id": mid}

        @app.patch("/dashboard/api/metrics/definitions/{metric_id}")
        async def update_metric_def(metric_id: int, body: dict, _user=Depends(_check_auth)):
            if self._metrics_store is None:
                raise HTTPException(503, "Metrics store not available")
            ok = await self._metrics_store.update_definition(
                metric_id,
                name=body.get("name"),
                category=body.get("category"),
                unit=body.get("unit"),
                description=body.get("description"),
                target_value=body.get("target_value"),
                is_active=body.get("is_active"),
            )
            if not ok:
                raise HTTPException(404, "Metric not found or nothing to update")
            return {"ok": True}

        @app.delete("/dashboard/api/metrics/definitions/{metric_id}")
        async def delete_metric_def(metric_id: int, _user=Depends(_check_auth)):
            if self._metrics_store is None:
                raise HTTPException(503, "Metrics store not available")
            ok = await self._metrics_store.delete_definition(metric_id)
            if not ok:
                raise HTTPException(404, "Metric not found")
            if self._activity_log:
                await self._activity_log.log("metric_log", "admin", "delete_metric",
                                             "metric", str(metric_id))
            return {"ok": True}

        @app.get("/dashboard/api/metrics/{metric_id}/history")
        async def get_metric_history(metric_id: int, days: int = 30, _user=Depends(_check_auth)):
            if self._metrics_store is None:
                return []
            return await self._metrics_store.get_history(metric_id, days=days)

        @app.post("/dashboard/api/metrics/{metric_id}/readings", status_code=201)
        async def add_metric_reading(metric_id: int, body: dict, _user=Depends(_check_auth)):
            if self._metrics_store is None:
                raise HTTPException(503, "Metrics store not available")
            rid = await self._metrics_store.add_reading(
                metric_id=metric_id,
                value=float(body.get("value", 0)),
                recorded_by="admin",
                notes=body.get("notes", ""),
            )
            if not rid:
                raise HTTPException(400, "Failed to add reading")
            if self._activity_log:
                await self._activity_log.log(
                    "metric_log", "admin", "add_reading", "metric", str(metric_id),
                    json.dumps({"value": body.get("value")}),
                )
            return {"id": rid}

        @app.delete("/dashboard/api/metrics/readings/{reading_id}")
        async def delete_metric_reading(reading_id: int, _user=Depends(_check_auth)):
            if self._metrics_store is None:
                raise HTTPException(503, "Metrics store not available")
            ok = await self._metrics_store.delete_reading(reading_id)
            if not ok:
                raise HTTPException(404, "Reading not found")
            return {"ok": True}

        # =============================================================
        # SCHEDULER
        # =============================================================
        @app.get("/dashboard/api/scheduler")
        async def get_scheduler(_user=Depends(_check_auth)):
            if self._scheduler is None:
                return []
            try:
                return self._scheduler.list_jobs()
            except Exception:
                return []

        # =============================================================
        # CONFIG
        # =============================================================
        @app.get("/dashboard/api/config")
        async def get_config(_user=Depends(_check_auth)):
            try:
                cfg = self._config.to_dict() if hasattr(self._config, "to_dict") else {}
                _SECRET_KEYS = ("key", "token", "pass", "secret", "password")

                def _mask(obj: Any, depth: int = 0) -> Any:
                    if depth > 10:
                        return obj
                    if isinstance(obj, dict):
                        return {
                            k: ("***" if any(s in k.lower() for s in _SECRET_KEYS) else _mask(v, depth + 1))
                            for k, v in obj.items()
                        }
                    if isinstance(obj, list):
                        return [_mask(i, depth + 1) for i in obj]
                    return obj

                return _mask(cfg)
            except Exception:
                return {}

        # =============================================================
        # SETTINGS
        # =============================================================
        @app.get("/dashboard/api/settings")
        async def get_settings(_user=Depends(_check_auth)):
            from antidote.config import CONFIG_PATH
            raw: dict = {}
            if os.path.exists(CONFIG_PATH):
                with open(CONFIG_PATH) as f:
                    raw = json.load(f)
            return {
                "name": raw.get("name", "Antidote"),
                "model": raw.get("providers", {}).get("openrouter", {}).get("model", ""),
                "max_context_memories": raw.get("memory", {}).get("max_context_memories", 10),
                "command_timeout": raw.get("safety", {}).get("max_command_timeout", 60),
            }

        @app.patch("/dashboard/api/settings")
        async def save_settings(body: dict, _user=Depends(_check_auth)):
            from antidote.config import CONFIG_PATH
            raw: dict = {}
            if os.path.exists(CONFIG_PATH):
                with open(CONFIG_PATH) as f:
                    raw = json.load(f)
            if "name" in body and str(body["name"]).strip():
                raw["name"] = str(body["name"]).strip()
            if "model" in body and str(body["model"]).strip():
                raw.setdefault("providers", {}).setdefault("openrouter", {})["model"] = str(body["model"]).strip()
            if "max_context_memories" in body:
                raw.setdefault("memory", {})["max_context_memories"] = max(1, int(body["max_context_memories"]))
            if "command_timeout" in body:
                raw.setdefault("safety", {})["max_command_timeout"] = max(5, int(body["command_timeout"]))
            with open(CONFIG_PATH, "w") as f:
                json.dump(raw, f, indent=2)
            return {"ok": True, "message": "Saved. Restart the service to apply changes."}

        @app.post("/dashboard/api/change-password")
        async def change_password_endpoint(body: dict, _user=Depends(_check_auth)):
            new_pass = str(body.get("password", "")).strip()
            if len(new_pass) < 6:
                raise HTTPException(400, "Password must be at least 6 characters")
            from antidote.security.secrets import SecretStore
            SecretStore().save_secret("DASHBOARD_PASSWORD", new_pass)
            return {"ok": True}

        @app.get("/dashboard/logout")
        async def logout_endpoint():
            """Return 401 to clear browser Basic Auth credentials."""
            return Response(
                content='<html><head><meta charset="UTF-8"><style>body{background:#0d1117;color:#c9d1d9;font-family:monospace;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}</style></head><body><div style="text-align:center"><h2 style="color:#00D26A">Logged out</h2><p style="margin:12px 0;color:#8b949e">Your session has been cleared.</p><a href="/dashboard/" style="color:#00D26A">Login again</a></div></body></html>',
                status_code=401,
                media_type="text/html",
                headers={"WWW-Authenticate": 'Basic realm="Antidote Dashboard"'},
            )

        self._app = app
