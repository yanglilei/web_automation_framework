"""PyQt 原生流程画布、节点、连线以及节点库拖拽。"""
import math

from PyQt5.QtCore import Qt,QRectF,QPointF,QMimeData,pyqtSignal,QLineF
from PyQt5.QtGui import (QBrush,QColor,QDrag,QFont,QPainter,QPainterPath,QPainterPathStroker,QPen,QPolygonF)
from PyQt5.QtWidgets import (QGraphicsItem,QGraphicsObject,QGraphicsPathItem,QGraphicsScene,QGraphicsView,
                             QMenu,QTreeWidget,QTreeWidgetItem)
from src.ui.widgets.desktop_style import CANVAS, desktop_theme

MIME="application/x-monster-workflow-node"
WIDTH,HEIGHT=220,104
BLUE=QColor("#2563a8")
ORANGE=QColor("#c27818")
TYPE_NAMES={"login":"登录","enter_course":"进入课程","monitor":"监控学习","score":"查询成绩",
            "choose_course":"选课","exam":"考试","upload":"上传","download":"下载","collect":"采集"}


class NodeLibrary(QTreeWidget):
    add_requested=pyqtSignal(int)

    def __init__(self,catalog):
        super().__init__()
        self.catalog=catalog
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setUniformRowHeights(True)
        self.itemDoubleClicked.connect(self._double)
        self.fill("")

    def fill(self,query):
        self.clear()
        groups={}
        query=query.strip().casefold()
        for node_id,node in self.catalog.items():
            kind=TYPE_NAMES.get(node["type"],node["type"] or "其他")
            if query and query not in f"{node['name']} {node['code']} {kind} {node['component_path']}".casefold():continue
            if kind not in groups:
                group=QTreeWidgetItem([kind])
                group.setFlags(group.flags() & ~Qt.ItemIsDragEnabled)
                self.addTopLevelItem(group)
                groups[kind]=group
            item=QTreeWidgetItem([node["name"]])
            item.setData(0,Qt.UserRole,node_id)
            item.setToolTip(0,f"{node['code']} · {node['component_path']}")
            if not node["status"]:
                item.setForeground(0,QBrush(QColor("#94a3b8")))
                item.setText(0,node["name"]+"（停用）")
            groups[kind].addChild(item)
        self.expandAll()

    def _double(self,item,column):
        node_id=item.data(0,Qt.UserRole)
        if node_id is not None:self.add_requested.emit(node_id)

    def startDrag(self,actions):
        item=self.currentItem()
        if not item:return
        node_id=item.data(0,Qt.UserRole)
        if node_id is None:return
        mime=QMimeData()
        mime.setData(MIME,str(node_id).encode())
        drag=QDrag(self)
        drag.setMimeData(mime)
        drag.exec_(Qt.CopyAction)


class FlowNode(QGraphicsObject):
    def __init__(self,node_id,data,start=False,issue=False):
        super().__init__()
        self.node_id,self.data=node_id,data
        self.start,self.issue=start,issue
        self.drag_origin=None
        self.connection_port=None
        self.setFlags(QGraphicsItem.ItemIsMovable|QGraphicsItem.ItemIsSelectable|
                      QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setZValue(2)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip(f"{data.get('code','')}  {data.get('component_path','')}")

    def boundingRect(self):
        return QRectF(-10,-10,WIDTH+20,HEIGHT+20)

    def shape(self):
        path=QPainterPath()
        path.addRoundedRect(QRectF(0,0,WIDTH,HEIGHT),10,10)
        for port in ("input","next","relogin"):
            p=self.port_local(port)
            path.addEllipse(p,9,9)
        return path

    def port_local(self,port):
        return {"input":QPointF(WIDTH/2,0),"next":QPointF(WIDTH/2,HEIGHT),
                "relogin":QPointF(WIDTH,HEIGHT/2)}[port]

    def port(self,port):
        return self.mapToScene(self.port_local(port))

    def paint(self,painter,option,widget=None):
        painter.setRenderHint(QPainter.Antialiasing)
        rect=QRectF(0,0,WIDTH,HEIGHT)
        border=QColor("#dc2626") if self.issue else QColor("#15803d") if self.start else QColor("#b9c9dd")
        if self.isSelected():border=QColor("#1768c7")
        painter.setPen(QPen(border,2.2 if self.isSelected() or self.start else 1.2))
        painter.setBrush(QColor("#ffffff"))
        painter.drawRoundedRect(rect,10,10)
        # 节点类型与起点标记放在同一行。
        kind=TYPE_NAMES.get(self.data.get("type"),self.data.get("type","未知节点"))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#e8f1ff"))
        painter.drawRoundedRect(QRectF(12,12,89,22),5,5)
        painter.setPen(QColor("#215a9c"))
        painter.setFont(QFont("Microsoft YaHei",9))
        painter.drawText(QRectF(15,12,83,22),Qt.AlignCenter,painter.fontMetrics().elidedText(kind,Qt.ElideRight,80))
        if self.start:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#dcfce7"))
            painter.drawRoundedRect(QRectF(150,12,57,22),5,5)
            painter.setPen(QColor("#166534"))
            painter.drawText(QRectF(150,12,57,22),Qt.AlignCenter,"起点")
        elif self.issue:
            painter.setPen(QColor("#b42318"))
            painter.drawText(QRectF(150,12,57,22),Qt.AlignCenter,"需修复")
        font=QFont("Microsoft YaHei",11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#1e3048"))
        title=painter.fontMetrics().elidedText(self.data.get("name",str(self.node_id)),Qt.ElideRight,192)
        painter.drawText(QRectF(12,42,196,24),Qt.AlignVCenter,title)
        painter.setFont(QFont("Microsoft YaHei",9))
        painter.setPen(QColor("#708197"))
        code=painter.fontMetrics().elidedText(self.data.get("code","") or f"节点 {self.node_id}",Qt.ElideRight,192)
        painter.drawText(QRectF(12,72,194,22),Qt.AlignVCenter,code)
        for port,color in (("input",QColor("#8299b5")),("next",BLUE),("relogin",ORANGE)):
            painter.setPen(QPen(color,1.8))
            painter.setBrush(Qt.white if port=="input" else color)
            painter.drawEllipse(self.port_local(port),6,6)

    def itemChange(self,change,value):
        result=super().itemChange(change,value)
        if change==QGraphicsItem.ItemPositionHasChanged and self.scene():
            self.scene().update_edges(self.node_id)
        return result

    def _hit_port(self,pos):
        for port in ("next","relogin"):
            if QLineF(pos,self.port_local(port)).length()<=13:return port
        return None

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            port=self._hit_port(event.pos())
            if port:
                self.connection_port=port
                self.scene().begin_connection(self,port,event.scenePos())
                event.accept()
                return
            self.drag_origin=QPointF(self.pos())
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self.connection_port:
            self.scene().move_connection(event.scenePos())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self.connection_port:
            self.connection_port=None
            self.scene().finish_connection(event.scenePos())
            event.accept()
            return
        super().mouseReleaseEvent(event)
        self.setCursor(Qt.OpenHandCursor)
        if self.drag_origin is not None and QLineF(self.drag_origin,self.pos()).length()>0.5:
            self.scene().node_moved.emit(self.node_id,self.pos().x(),self.pos().y())
        self.drag_origin=None

    def contextMenuEvent(self,event):
        self.scene().node_context.emit(self.node_id,event.screenPos())
        event.accept()


def edge_path(source,target,kind,same=False):
    path=QPainterPath(source)
    if kind=="relogin":
        side=max(source.x(),target.x())+65
        if same:
            side+=25
        path.cubicTo(QPointF(side,source.y()),QPointF(side,target.y()),target)
    elif target.y()>source.y()+25:
        mid=(source.y()+target.y())/2
        path.cubicTo(QPointF(source.x(),mid),QPointF(target.x(),mid),target)
    else:
        side=max(source.x(),target.x())+WIDTH/2+45
        path.cubicTo(QPointF(source.x(),source.y()+45),QPointF(side,source.y()+45),
                     QPointF(side,(source.y()+target.y())/2))
        path.cubicTo(QPointF(side,target.y()-45),QPointF(target.x(),target.y()-45),target)
    return path


class FlowEdge(QGraphicsPathItem):
    def __init__(self,source,target,kind):
        super().__init__()
        self.source,self.target,self.kind=source,target,kind
        self.color=ORANGE if kind=="relogin" else BLUE
        pen=QPen(self.color,2.3,Qt.DashLine if kind=="relogin" else Qt.SolidLine)
        pen.setCapStyle(Qt.RoundCap)
        self.setPen(pen)
        self.setZValue(0)
        self.setToolTip("异常重登" if kind=="relogin" else "正常执行")
        self.update_path()

    def update_path(self):
        a=self.source.port("relogin" if self.kind=="relogin" else "next")
        b=self.target.port("relogin" if self.kind=="relogin" else "input")
        if self.kind=="relogin":
            b+=QPointF(0,-22)
        self.setPath(edge_path(a,b,self.kind,self.source is self.target))

    def boundingRect(self):
        return super().boundingRect().adjusted(-10,-10,10,10)

    def shape(self):
        stroker=QPainterPathStroker()
        stroker.setWidth(12)
        return stroker.createStroke(self.path())

    def paint(self,painter,option,widget=None):
        super().paint(painter,option,widget)
        end=self.path().pointAtPercent(1)
        back=self.path().pointAtPercent(.97)
        angle=math.atan2(end.y()-back.y(),end.x()-back.x())
        poly=QPolygonF([end,QPointF(end.x()-11*math.cos(angle-.43),end.y()-11*math.sin(angle-.43)),
                             QPointF(end.x()-11*math.cos(angle+.43),end.y()-11*math.sin(angle+.43))])
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.color)
        painter.drawPolygon(poly)

    def contextMenuEvent(self,event):
        menu=QMenu()
        remove=menu.addAction("移除重登连线" if self.kind=="relogin" else "移除正常连线")
        if menu.exec_(event.screenPos())==remove:
            self.scene().connection_requested.emit(self.source.node_id,None,self.kind)
        event.accept()


class FlowScene(QGraphicsScene):
    connection_requested=pyqtSignal(int,object,str)
    node_moved=pyqtSignal(int,float,float)
    node_context=pyqtSignal(int,object)
    connection_notice=pyqtSignal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.edges=[]
        self.items_by_id={}
        self.pending=None
        self._apply_theme()
        desktop_theme().changed.connect(self._apply_theme)

    def _apply_theme(self):
        self.setBackgroundBrush(QColor(desktop_theme().color(CANVAS)))

    def drawBackground(self,painter,rect):
        super().drawBackground(painter,rect)
        step=24
        painter.setPen(QPen(QColor("#d7e0ec"),0))
        left=int(math.floor(rect.left()/step))*step
        top=int(math.floor(rect.top()/step))*step
        for x in range(left,int(rect.right())+step,step):
            for y in range(top,int(rect.bottom())+step,step):
                painter.drawPoint(x,y)

    def update_edges(self,node_id):
        for edge in self.edges:
            if edge.source.node_id==node_id or edge.target.node_id==node_id:edge.update_path()

    def begin_connection(self,node,port,point):
        line=QGraphicsPathItem()
        line.setPen(QPen(ORANGE if port=="relogin" else BLUE,2,Qt.DashLine))
        line.setZValue(5)
        self.addItem(line)
        self.pending=(node,port,line)
        self.move_connection(point)
        self.connection_notice.emit("拖到目标节点完成重登连线" if port=="relogin" else "拖到目标节点完成正常连线")

    def move_connection(self,point):
        if self.pending:
            node,port,line=self.pending
            line.setPath(edge_path(node.port(port),point,port))

    def finish_connection(self,point):
        if not self.pending:return
        node,port,line=self.pending
        self.pending=None
        self.removeItem(line)
        target=next((item for item in self.items(point) if isinstance(item,FlowNode)),None)
        if target is not None:
            self.connection_requested.emit(node.node_id,target.node_id,port)
        else:self.connection_notice.emit("未选择目标节点")


class FlowView(QGraphicsView):
    node_dropped=pyqtSignal(int,float,float)
    zoom_changed=pyqtSignal(int)

    def __init__(self,scene):
        super().__init__(scene)
        self.setAcceptDrops(True)
        self.setRenderHint(QPainter.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.pan_point=None

    def zoom(self,factor):
        current=self.transform().m11()
        target=max(.15,min(2.5,current*factor))
        actual=target/current
        self.scale(actual,actual)
        self.zoom_changed.emit(round(self.transform().m11()*100))

    def wheelEvent(self,event):
        self.zoom(1.15 if event.angleDelta().y()>0 else 1/1.15)
        event.accept()

    def fit_nodes(self):
        rect=self.scene().itemsBoundingRect().adjusted(-55,-55,55,55)
        if rect.isValid() and not rect.isEmpty():
            self.fitInView(rect,Qt.KeepAspectRatio)
            if self.transform().m11()>1.2:
                self.resetTransform()
                self.centerOn(rect.center())
        self.zoom_changed.emit(round(self.transform().m11()*100))

    def dragEnterEvent(self,event):
        if event.mimeData().hasFormat(MIME):event.acceptProposedAction()
        else:super().dragEnterEvent(event)

    def dragMoveEvent(self,event):
        if event.mimeData().hasFormat(MIME):event.acceptProposedAction()
        else:super().dragMoveEvent(event)

    def dropEvent(self,event):
        if event.mimeData().hasFormat(MIME):
            node_id=int(bytes(event.mimeData().data(MIME)).decode())
            point=self.mapToScene(event.pos())
            self.node_dropped.emit(node_id,point.x()-WIDTH/2,point.y()-HEIGHT/2)
            event.acceptProposedAction()
        else:super().dropEvent(event)

    def mousePressEvent(self,event):
        if event.button()==Qt.MiddleButton:
            self.pan_point=event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self.pan_point is not None:
            delta=event.pos()-self.pan_point
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
            self.pan_point=event.pos()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MiddleButton and self.pan_point is not None:
            self.pan_point=None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)
