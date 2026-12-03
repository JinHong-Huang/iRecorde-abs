"""Teacher UI using the Qt dependency already used by PsychoPy setup dialogs."""
from .local_relay import DEFAULT_RECEIVED, DEFAULT_RELAY, TeacherReceiver


def run_teacher(relay_dir=DEFAULT_RELAY, state_dir=DEFAULT_RECEIVED, delay=0, transport=None):
    from pathlib import Path
    from PyQt6 import QtCore, QtWidgets
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure

    class TeacherWindow(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle('TCIPA · 教师端 · ' + (transport.label if transport else '本机模拟传输'))
            self.resize(1380, 880)
            self.receiver = TeacherReceiver(relay_dir, state_dir, delay, transport).start()
            layout = QtWidgets.QVBoxLayout(self)
            controls = QtWidgets.QHBoxLayout()
            self.path = QtWidgets.QLabel(transport.label if transport else str(Path(relay_dir).resolve()))
            choose = QtWidgets.QPushButton('选择中转目录')
            choose.clicked.connect(self.choose_directory)
            if transport:
                choose.setText('FTP 本机中转')
                choose.setEnabled(False)
                self.path.setToolTip(f'FTP 下载缓存：{self.receiver.relay_dir}')
            controls.addWidget(choose)
            controls.addWidget(self.path, 1)
            controls.addWidget(QtWidgets.QLabel('模拟接收延时（秒）'))
            self.delay = QtWidgets.QDoubleSpinBox()
            self.delay.setRange(0, 3600)
            self.delay.setValue(delay)
            self.delay.valueChanged.connect(lambda v: setattr(self.receiver, 'delay', v))
            controls.addWidget(self.delay)
            self.pause = QtWidgets.QPushButton('暂停接收')
            self.pause.setCheckable(True)
            self.pause.toggled.connect(self.pause_changed)
            controls.addWidget(self.pause)
            self.monitor = QtWidgets.QCheckBox('监控所有学生')
            self.monitor.toggled.connect(lambda v: setattr(self.receiver, 'monitor_enabled', v))
            controls.addWidget(self.monitor)
            layout.addLayout(controls)
            layout.addWidget(QtWidgets.QLabel(f'接收存档：{Path(state_dir).resolve()}；30 秒无新接收仅提示等待，不判断离线。'))
            self.table = QtWidgets.QTableWidget(0, 10)
            self.table.setHorizontalHeaderLabels(['学生代号', '姓名', '会话 ID', '作答数', '正确率', '最新数据产生时间', '本机最后接收时间', '会话状态', '拟合', '最新 H'])
            self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            layout.addWidget(self.table, 2)
            self.detail = QtWidgets.QLabel('选择会话查看详情；未开启监控。')
            self.detail.setWordWrap(True)
            layout.addWidget(self.detail)
            self.figure = Figure(figsize=(8, 3), tight_layout=True)
            self.canvas = FigureCanvasQTAgg(self.figure)
            self.axes = self.figure.add_subplot(111)
            layout.addWidget(self.canvas, 3)
            self.errors = QtWidgets.QLabel('')
            self.errors.setWordWrap(True)
            layout.addWidget(self.errors)
            self.timer = QtCore.QTimer(self)
            self.timer.timeout.connect(self.refresh)
            self.timer.start(400)
            self.last_plot = None

        def pause_changed(self, checked):
            self.receiver.paused = checked
            self.pause.setText('恢复接收' if checked else '暂停接收')

        def choose_directory(self):
            directory = QtWidgets.QFileDialog.getExistingDirectory(self, '选择本机共享中转目录', self.path.text())
            if directory:
                self.receiver.relay_dir = Path(directory)
                self.path.setText(directory)

        def refresh(self):
            selected = self.table.currentRow()
            sid = self.table.item(selected, 2).text() if selected >= 0 and self.table.item(selected, 2) else None
            rows = sorted(self.receiver.get_snapshot(), key=lambda r: r['session_id'])
            self.table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                values = [row['student_id'], row['name'], row['session_id'], row['count'],
                          f"{row['accuracy']:.1%}" if row['accuracy'] is not None else '--',
                          row['produced_at'], row['received_at'], row['status'], row['fit_method'],
                          f"{row['fit'][0]:.4f}" if row['fit'] else '数据不足']
                for j, value in enumerate(values):
                    self.table.setItem(i, j, QtWidgets.QTableWidgetItem(str(value)))
                if row['session_id'] == sid:
                    self.table.selectRow(i)
            index = self.table.currentRow()
            if 0 <= index < len(rows):
                row = rows[index]
                fit = row['fit']
                metrics = (f"H={fit[0]:.6f}  R²={fit[2]}  MSE={row['mse']:.6g}  MAE={row['mae']:.6g}" if fit else '数据不足')
                self.detail.setText(f"{row['session_id']} | {row['fit_method']} | flip_to_key_rt_seconds（秒） | "
                                    f"已算 {row['calculated']}/{row['count']} | 均值={row['mean']:.4f} SD={row['std']:.4f} "
                                    f"R={row['range']:.4f} R/S={row['rs']} | {metrics} | "
                                    + ('监控开启' if self.monitor.isChecked() else '监控关闭，保留已有结果；继续接收'))
                plot_key = (row['session_id'], row['calculated'])
                if self.last_plot != plot_key:
                    self.last_plot = plot_key
                    self.axes.clear()
                    self.axes.scatter(row['xs'], row['ys'], s=9, color='#2458a6')
                    if fit:
                        xs = [min(row['xs']), max(row['xs'])]
                        self.axes.plot(xs, [fit[0]*x+fit[1] for x in xs], color='#c44e52')
                    self.axes.set(xlabel='log10(m)', ylabel='log10(R/S)', title=f"{row['fit_method']} | {row['session_id'][:8]}")
                    self.canvas.draw_idle()
            messages = list(self.receiver.errors.items())
            self.errors.setText(f'异常文件 {len(messages)}；' + '; '.join(f'{p}: {e}' for p, e in messages[-2:]) + (' | ' + self.receiver.error if self.receiver.error else ''))

        def closeEvent(self, event):
            self.timer.stop()
            self.receiver.close()
            event.accept()

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = TeacherWindow()
    window.show()
    return app.exec()
