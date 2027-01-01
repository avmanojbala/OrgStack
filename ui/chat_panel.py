"""Chat sidebar panel: Anthropic API key (OS keychain), model choice and a privacy note; opens the Chat tab."""

from __future__ import annotations

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from security.credential_store import CredentialStore, CredentialStoreError
from services import llm

MODEL_KEY = "chat/model"

PRIVACY = ("Chat sends your messages and the org data its tools read (query results, object descriptions, limits) to "
           "Anthropic's API using your own key. Org access tokens are never sent. Chat is read-only.")


class ChatSettings(QObject):
    """The API key (keychain) and model choice shared by the panel and the Chat tab."""

    changed = Signal()

    def __init__(self, store: CredentialStore, settings: QSettings | None = None, parent=None) -> None:
        super().__init__(parent)
        self._store = store
        self._settings = settings

    def api_key(self) -> str | None:
        try:
            return llm.load_key(self._store)
        except CredentialStoreError:
            return None

    def has_key(self) -> bool:
        return bool(self.api_key())

    def save_key(self, key: str) -> None:
        llm.save_key(self._store, key)  # raises LlmError on a malformed key
        self.changed.emit()

    def remove_key(self) -> None:
        llm.delete_key(self._store)
        self.changed.emit()

    def model(self) -> str:
        m = str(self._settings.value(MODEL_KEY, llm.DEFAULT_MODEL)) if self._settings else llm.DEFAULT_MODEL
        return m if m in llm.MODELS else llm.DEFAULT_MODEL

    def set_model(self, model: str) -> None:
        if model in llm.MODELS and self._settings is not None:
            self._settings.setValue(MODEL_KEY, model)
        self.changed.emit()


class ChatPanel(QWidget):
    open_requested = Signal()

    def __init__(self, chat: ChatSettings, parent=None) -> None:
        super().__init__(parent)
        self._chat = chat
        title = QLabel("Chat")
        title.setObjectName("PanelTitle")
        intro = QLabel("Ask questions about the selected org in plain English. Chat can run read-only queries and describes "
                       "for you; it cannot change anything.")
        intro.setObjectName("PanelHint")
        intro.setWordWrap(True)

        key_label = QLabel("Anthropic API key")
        key_label.setObjectName("PanelHint")
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("sk-ant-…")
        self.key_edit.setClearButtonEnabled(True)
        self.save_button = QPushButton("Save key")
        self.remove_button = QPushButton("Remove")
        self.status = QLabel("")
        self.status.setObjectName("PanelHint")
        self.status.setWordWrap(True)
        keys = QHBoxLayout()
        keys.addWidget(self.save_button)
        keys.addWidget(self.remove_button)

        model_label = QLabel("Model")
        model_label.setObjectName("PanelHint")
        self.model_box = QComboBox()
        self.model_box.addItems(list(llm.MODELS))
        self.model_box.setCurrentText(chat.model())

        self.open_button = QPushButton("Open chat")
        self.open_button.setObjectName("SendButton")
        note = QLabel(PRIVACY)
        note.setObjectName("PanelHint")
        note.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        for w in (title, intro, key_label, self.key_edit):
            layout.addWidget(w)
        layout.addLayout(keys)
        layout.addWidget(self.status)
        layout.addWidget(model_label)
        layout.addWidget(self.model_box)
        layout.addWidget(self.open_button)
        layout.addWidget(note)
        layout.addStretch(1)

        self.save_button.clicked.connect(self._save)
        self.key_edit.returnPressed.connect(self._save)
        self.remove_button.clicked.connect(self._remove)
        self.model_box.currentTextChanged.connect(chat.set_model)
        self.open_button.clicked.connect(self.open_requested)
        self._refresh()

    def _refresh(self) -> None:
        has = self._chat.has_key()
        self.status.setText("A key is saved in your OS keychain." if has else "No key saved yet.")
        self.remove_button.setEnabled(has)

    def _save(self) -> None:
        key = self.key_edit.text()
        if not key.strip():
            return
        try:
            self._chat.save_key(key)
        except (llm.LlmError, CredentialStoreError) as exc:
            self.status.setText(str(exc))
            return
        self.key_edit.clear()  # never shown again
        self._refresh()

    def _remove(self) -> None:
        try:
            self._chat.remove_key()
        except CredentialStoreError as exc:
            self.status.setText(str(exc))
            return
        self._refresh()
