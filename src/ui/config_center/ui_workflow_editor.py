"""可视化流程编辑器。所有图形修改进入撤销栈，保存时原子提交。"""
from PyQt5.QtCore import Qt,QTimer,QPointF,QRectF
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QLineEdit,QSplitter,QWidget,
                             QMessageBox,QMenu,QShortcut,QUndoStack,QUndoCommand,QPlainTextEdit,QDialogButtonBox)

from src.frame.common.exceptions import BusinessException
from src.frame.services.workflow_service import WorkflowService,safe_ref
from src.ui.config_center.workflow_canvas import NodeLibrary,FlowNode,FlowEdge,FlowScene,FlowView,WIDTH,HEIGHT
from src.ui.config_center.workflow_properties import WorkflowProperties
from src.ui.widgets.desktop_style import use_theme


class StateCommand(QUndoCommand):
    def __init__(self,editor,before,after,label):
        super().__init__(label)
        self.editor,self.before,self.after=editor,before.clone(),after.clone()

    def undo(self):self.editor.use_state(self.before)
    def redo(self):self.editor.use_state(self.after)


class WorkflowEditor(QDialog):
    def __init__(self,template_id,parent=None,service=None):
        super().__init__(parent)
        self.service=service or WorkflowService()
        self.session=self.service.load(template_id)
        self.state=self.session.initial.clone()
        self.stack=QUndoStack(self)
        self.selected_id=None
        self.rendering=False
        self.refresh_queued=False
        self.setWindowTitle("流程编辑 · "+self.session.template["name"])
        self.setWindowFlags(self.windowFlags()|Qt.WindowMaximizeButtonHint|Qt.WindowMinimizeButtonHint)
        self.resize(1360,765)
        use_theme(self, """
            QDialog { background:#f5f7fb; }
            QLabel { color:#24364a; }
            QPushButton { background:white;border:1px solid #c8d5e4;border-radius:4px;padding:6px 12px;color:#274a6e; }
            QPushButton:hover { background:#e9f2ff; }
            QPushButton:disabled { color:#a0aab8;background:#f1f4f8; }
            QPushButton#primary:enabled { background:#1665c1;color:white;border-color:#1665c1; }
            QLineEdit,QComboBox,QSpinBox,QPlainTextEdit { background:white;border:1px solid #bfccdc;border-radius:4px;padding:4px; }
            QComboBox QAbstractItemView {
                background:white;color:#24364a;border:1px solid #bfccdc;
                selection-background-color:#175fae;selection-color:white;
            }
            QComboBox QAbstractItemView::item:hover,
            QComboBox QAbstractItemView::item:selected { background:#175fae;color:white; }
            QTreeWidget { background:white;border:1px solid #d9e3ef;border-radius:5px; }
            QTreeWidget::item { padding:5px; }
            QTreeWidget::item:selected { background:#e4efff;color:#175fae; }
            QGroupBox { border:1px solid #dbe3ee;border-radius:5px;margin-top:9px;padding-top:9px;font-weight:600; }
            QGroupBox::title { subcontrol-origin:margin;left:8px;padding:0 4px; }
            QScrollArea { border:0; }
        """)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(12,10,12,8)
        toolbar=QHBoxLayout()
        close=QPushButton("返回")
        close.clicked.connect(self.close)
        toolbar.addWidget(close)
        title=QLabel(self.session.template["name"])
        title.setTextFormat(Qt.PlainText)
        title.setStyleSheet("font-size:17px;font-weight:bold")
        toolbar.addWidget(title)
        self.undo_btn=QPushButton("撤销")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn=QPushButton("重做")
        self.redo_btn.clicked.connect(self.redo)
        toolbar.addWidget(self.undo_btn)
        toolbar.addWidget(self.redo_btn)
        toolbar.addSpacing(6)
        auto=QPushButton("自动布局")
        auto.clicked.connect(self.auto_layout)
        toolbar.addWidget(auto)
        fit=QPushButton("适应画布")
        fit.clicked.connect(lambda:self.view.fit_nodes())
        toolbar.addWidget(fit)
        minus=QPushButton("−")
        minus.clicked.connect(lambda:self.view.zoom(1/1.2))
        plus=QPushButton("+")
        plus.clicked.connect(lambda:self.view.zoom(1.2))
        toolbar.addWidget(minus)
        toolbar.addWidget(plus)
        toolbar.addStretch()
        validate=QPushButton("校验")
        validate.clicked.connect(self.check)
        toolbar.addWidget(validate)
        self.save_btn=QPushButton("保存流程")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save)
        toolbar.addWidget(self.save_btn)
        layout.addLayout(toolbar)
        splitter=QSplitter(Qt.Horizontal)
        library_panel=QWidget()
        library_layout=QVBoxLayout(library_panel)
        library_layout.setContentsMargins(0,0,6,0)
        library_title=QLabel("节点库")
        library_title.setStyleSheet("font-size:16px;font-weight:bold")
        library_layout.addWidget(library_title)
        search=QLineEdit()
        search.setPlaceholderText("搜索节点名称 / 编号")
        search.setClearButtonEnabled(True)
        library_layout.addWidget(search)
        self.library=NodeLibrary(self.session.catalog)
        search.textChanged.connect(self.library.fill)
        self.library.add_requested.connect(self.add_center)
        library_layout.addWidget(self.library,1)
        library_note=QLabel("拖到画布或双击添加节点")
        library_note.setWordWrap(True)
        library_note.setStyleSheet("color:#60738c;font-size:12px")
        library_layout.addWidget(library_note)
        splitter.addWidget(library_panel)
        canvas=QWidget()
        canvas_layout=QVBoxLayout(canvas)
        canvas_layout.setContentsMargins(0,0,0,0)
        legend=QHBoxLayout()
        normal=QLabel("● 蓝色端口 / 正常执行")
        normal.setStyleSheet("color:#2563a8")
        retry=QLabel("● 橙色端口 / 异常重登")
        retry.setStyleSheet("color:#c27818")
        legend.addWidget(normal)
        legend.addWidget(retry)
        legend.addStretch()
        instructions=QLabel("拖动端口连线 · 滚轮缩放 · 中键平移")
        instructions.setStyleSheet("color:#64748b;font-size:11px")
        canvas_layout.addLayout(legend)
        canvas_layout.addWidget(instructions)
        self.scene=FlowScene(self)
        self.view=FlowView(self.scene)
        self.view.setStyleSheet("border:1px solid #d1dce9;border-radius:5px")
        canvas_layout.addWidget(self.view,1)
        splitter.addWidget(canvas)
        self.properties=WorkflowProperties()
        self.properties.setMinimumWidth(380)
        splitter.addWidget(self.properties)
        splitter.setSizes([215,570,545])
        splitter.setStretchFactor(0,0)
        splitter.setStretchFactor(1,1)
        splitter.setStretchFactor(2,0)
        layout.addWidget(splitter,1)
        footer=QHBoxLayout()
        self.status=QLabel()
        footer.addWidget(self.status,1)
        self.zoom_label=QLabel("100%")
        footer.addWidget(self.zoom_label)
        layout.addLayout(footer)
        self.scene.selectionChanged.connect(self.on_selection)
        self.scene.connection_requested.connect(self.on_connect)
        self.scene.node_moved.connect(self.on_moved)
        self.scene.node_context.connect(self.context_menu)
        self.scene.connection_notice.connect(self.status.setText)
        self.view.node_dropped.connect(self.add_node)
        self.view.zoom_changed.connect(lambda percent:self.zoom_label.setText(f"{percent}%"))
        self.properties.apply_requested.connect(self.flush_properties)
        self.properties.discard_requested.connect(self.reload_properties)
        self.properties.dirty_changed.connect(self.update_status)
        self.properties.start_requested.connect(self.set_start)
        self.properties.remove_requested.connect(self.remove_node)
        self.stack.indexChanged.connect(self.update_status)
        QShortcut(QKeySequence.Save,self,activated=self.save)
        for sequence,callback in ((QKeySequence.Undo,self.undo),(QKeySequence.Redo,self.redo),(QKeySequence.Delete,self.delete_selected)):
            shortcut=QShortcut(sequence,self.view,activated=callback)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self.render_graph()
        QTimer.singleShot(0,self.view.fit_nodes)

    def use_state(self,state):
        self.state=state.clone()
        if self.selected_id not in self.state.nodes:
            self.selected_id=None
        self.schedule_render()

    def commit(self,new,label):
        if new!=self.state:
            self.stack.push(StateCommand(self,self.state,new,label))
        else:
            self.schedule_render()

    def schedule_render(self):
        if not self.refresh_queued:
            self.refresh_queued=True
            QTimer.singleShot(0,self.render_graph)

    def render_graph(self):
        if self.scene.mouseGrabberItem() is not None:
            self.refresh_queued=True
            QTimer.singleShot(30,self.render_graph)
            return
        self.refresh_queued=False
        center=self.view.mapToScene(self.view.viewport().rect().center())
        self.rendering=True
        try:
            self.scene.edges=[]
            self.scene.items_by_id={}
            self.scene.pending=None
            self.scene.clear()
            for node_id,row in self.state.nodes.items():
                data=self.session.catalog.get(node_id,{"name":f"缺失节点 {node_id}"})
                issue=False
                try:
                    enabled,target=self.state.relogin(node_id,self.session.catalog)
                    issue=enabled and target not in self.state.nodes
                    for value in (row["pre_node_id"],row["next_node_id"]):
                        if value not in (None,"") and safe_ref(value) not in self.state.nodes:issue=True
                except (BusinessException,KeyError):issue=True
                item=FlowNode(node_id,data,safe_ref(self.state.start_node_id)==node_id,issue)
                self.scene.addItem(item)
                x,y=self.state.positions[node_id]
                item.setPos(x,y)
                self.scene.items_by_id[node_id]=item
            for node_id,row in self.state.nodes.items():
                source=self.scene.items_by_id[node_id]
                normal=self.scene.items_by_id.get(safe_ref(row["next_node_id"]))
                targets=[(normal,"next")]
                try:
                    enabled,target=self.state.relogin(node_id,self.session.catalog)
                    if enabled:targets.append((self.scene.items_by_id.get(target),"relogin"))
                except (BusinessException,KeyError):pass
                for target,kind in targets:
                    if target is not None:
                        edge=FlowEdge(source,target,kind)
                        self.scene.addItem(edge)
                        self.scene.edges.append(edge)
            rect=self.scene.itemsBoundingRect()
            if not rect.isValid():rect=QRectF(0,0,800,600)
            self.scene.setSceneRect(rect.adjusted(-550,-400,550,400))
            self.view.centerOn(center)
            if self.selected_id in self.scene.items_by_id:
                self.scene.items_by_id[self.selected_id].setSelected(True)
            if not self.properties.dirty:
                self.reload_properties()
        finally:self.rendering=False
        self.update_status()

    def reload_properties(self):
        if self.selected_id in self.state.nodes:
            self.properties.load(self.state,self.session,self.selected_id)
        else:self.properties.clear()
        self.update_status()

    def flush_properties(self):
        if not self.properties.dirty:return True
        new=self.state.clone()
        try:
            self.properties.apply_to(new,self.session.catalog)
        except Exception as exc:
            QMessageBox.warning(self,"节点属性校验失败",str(exc))
            return False
        self.properties.dirty=False
        self.commit(new,"修改节点属性")
        return True

    def on_selection(self):
        if self.rendering:return
        selected=[item for item in self.scene.selectedItems() if isinstance(item,FlowNode)]
        node_id=selected[-1].node_id if selected else None
        if node_id==self.selected_id:return
        if not self.flush_properties():
            self.rendering=True
            try:
                self.scene.clearSelection()
                if self.selected_id in self.scene.items_by_id:self.scene.items_by_id[self.selected_id].setSelected(True)
            finally:self.rendering=False
            return
        self.selected_id=node_id
        # 每次只编辑一个节点，防止多选移动造成部分位置漏存。
        if len(selected)>1:
            self.rendering=True
            for item in selected:
                if item.node_id!=node_id:item.setSelected(False)
            self.rendering=False
        self.reload_properties()
        self.update_status()

    def add_center(self,node_id):
        point=self.view.mapToScene(self.view.viewport().rect().center())
        self.add_node(node_id,point.x()-WIDTH/2,point.y()-HEIGHT/2)

    def add_node(self,node_id,x,y):
        if not self.flush_properties():return
        if node_id in self.state.nodes:
            self.selected_id=node_id
            self.schedule_render()
            self.view.centerOn(QPointF(*self.state.positions[node_id]))
            self.status.setText("该节点已经配置，已定位到现有节点")
            return
        new=self.state.clone()
        while any(abs(x-p[0])<WIDTH+15 and abs(y-p[1])<HEIGHT+15 for p in new.positions.values()):
            y+=HEIGHT+30
        try:
            new.add(node_id,(x,y))
            self.selected_id=node_id
            self.commit(new,"添加节点")
        except BusinessException as exc:QMessageBox.warning(self,"添加失败",str(exc))

    def on_moved(self,node_id,x,y):
        if not self.flush_properties():
            self.schedule_render()
            return
        if node_id in self.state.nodes:
            new=self.state.clone()
            new.positions[node_id]=(x,y)
            self.commit(new,"移动节点")

    def on_connect(self,source,target,kind):
        if not self.flush_properties():return
        try:
            new=self.state.clone()
            if kind=="relogin":new.connect_relogin(source,target)
            else:new.connect(source,target)
            self.selected_id=source
            self.commit(new,"修改重登连线" if kind=="relogin" else "修改正常连线")
        except BusinessException as exc:QMessageBox.warning(self,"连线失败",str(exc))

    def set_start(self,node_id):
        if not self.flush_properties():return
        new=self.state.clone()
        new.start_node_id=node_id
        self.selected_id=node_id
        self.commit(new,"设置起点")

    def remove_node(self,node_id):
        if not self.flush_properties():return
        if node_id not in self.state.nodes:return
        name=self.session.catalog.get(node_id,{}).get("name",str(node_id))
        text=f"从模板移除「{name}」，同时清理指向它的连线和重登规则。"
        if safe_ref(self.state.start_node_id)==node_id:text+="\n起点将被清空。"
        if QMessageBox.question(self,"确认移除节点",text)!=QMessageBox.Yes:return
        try:
            new=self.state.clone()
            new.remove(node_id,self.session.catalog)
            if self.selected_id==node_id:self.selected_id=None
            self.commit(new,"移除节点")
        except BusinessException as exc:QMessageBox.warning(self,"移除失败",str(exc))

    def delete_selected(self):
        if self.selected_id is not None:self.remove_node(self.selected_id)

    def context_menu(self,node_id,point):
        menu=QMenu(self)
        start=menu.addAction("设为起始节点")
        clear_next=menu.addAction("移除正常连线")
        clear_retry=menu.addAction("移除重登连线")
        menu.addSeparator()
        remove=menu.addAction("从模板移除")
        action=menu.exec_(point)
        if action==start:self.set_start(node_id)
        elif action==clear_next:self.on_connect(node_id,None,"next")
        elif action==clear_retry:self.on_connect(node_id,None,"relogin")
        elif action==remove:self.remove_node(node_id)

    def auto_layout(self):
        if not self.flush_properties():return
        new=self.state.clone()
        new.auto_layout()
        self.commit(new,"自动布局")
        QTimer.singleShot(0,self.view.fit_nodes)

    def undo(self):
        if self.flush_properties():self.stack.undo()

    def redo(self):
        if self.flush_properties():self.stack.redo()

    def update_status(self,*_):
        self.undo_btn.setEnabled(self.stack.canUndo())
        self.redo_btn.setEnabled(self.stack.canRedo())
        errors,warnings=self.service.validate(self.state,self.session.catalog)
        state="属性尚未应用" if self.properties.dirty else "尚未保存" if not self.stack.isClean() else "已保存"
        text=f"节点 {len(self.state.nodes)} 个   ·   {state}   ·   "
        text+=f"{len(errors)} 项错误 / {len(warnings)} 项提醒" if errors or warnings else "流程检查通过"
        self.status.setText(text)
        self.status.setStyleSheet("color:#b42318" if errors else "color:#60738c")

    def check(self):
        if not self.flush_properties():return
        errors,warnings=self.service.validate(self.state,self.session.catalog)
        content=["错误："+e for e in errors]+["提醒："+w for w in warnings]+self.session.notices
        if not content:
            QMessageBox.information(self,"流程校验","流程检查通过")
            return
        QMessageBox.warning(self,"流程检查结果","\n".join(content))

    def save(self):
        if not self.flush_properties():return False
        errors,warnings=self.service.validate(self.state,self.session.catalog)
        if errors:
            QMessageBox.warning(self,"保存前校验失败","\n".join(errors))
            return False
        if warnings and QMessageBox.question(self,"流程检查提醒","\n".join(warnings)+"\n\n仍然保存草稿？")!=QMessageBox.Yes:
            return False
        try:
            self.session=self.service.save(self.session,self.state)
        except Exception as exc:
            QMessageBox.warning(self,"保存失败，草稿已保留",str(exc))
            return False
        self.state=self.session.initial.clone()
        self.stack.setClean()
        self.schedule_render()
        QMessageBox.information(self,"保存成功","流程和画布布局已保存")
        return True

    def may_close(self):
        if self.stack.isClean() and not self.properties.dirty:return True
        result=QMessageBox.question(self,"保存流程","有尚未保存的修改，是否保存？",
                                    QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel)
        if result==QMessageBox.Cancel:return False
        return self.save() if result==QMessageBox.Save else True

    def closeEvent(self,event):
        if self.may_close():
            self.done(QDialog.Rejected)
            event.accept()
        else:event.ignore()

    def reject(self):
        if self.may_close():super().reject()
