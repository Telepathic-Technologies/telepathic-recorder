import SwiftUI
import AppKit

@MainActor final class AppDelegate: NSObject, NSApplicationDelegate {
    var recorder: Recorder?
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let recorder = recorder, recorder.hasSession else { return .terminateNow }
        if recorder.busy { return .terminateCancel }
        Task { @MainActor in
            await recorder.finish()
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}

@main
@MainActor struct RecorderApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var recorder = Recorder()
    var body: some Scene {
        WindowGroup("Telepathic Recorder", id: "recorder") {
            RecorderView(recorder: recorder)
                .onAppear { delegate.recorder = recorder }
        }.defaultSize(width: 650, height: 630)
        MenuBarExtra {
            RecorderMenu(recorder: recorder)
        } label: {
            Label(recorder.active ? "REC" : "EEG", systemImage: recorder.active ? "record.circle.fill" : "waveform.path")
        }
    }
}

@MainActor struct RecorderMenu: View {
    @ObservedObject var recorder: Recorder
    @Environment(\.openWindow) private var openWindow
    var body: some View {
            Text(recorder.status)
            Button(recorder.active ? "Pause recording" : "Resume / start") {
                Task { if recorder.active { await recorder.pause() } else { await recorder.start() } }
            }.disabled(recorder.busy || !recorder.consent)
            Button("End session") { Task { await recorder.finish() } }.disabled(recorder.busy || !recorder.hasSession)
            Button("Show recorder") { openWindow(id: "recorder"); NSApp.activate(ignoringOtherApps: true) }
            Button("Quit") { NSApp.terminate(nil) }
    }
}

@MainActor struct RecorderView: View {
    @ObservedObject var recorder: Recorder
    var body: some View {
        ScrollView {
        VStack(alignment: .leading, spacing: 14) {
            Text("Telepathic Recorder").font(.largeTitle.bold())
            Label(recorder.status, systemImage: recorder.active ? "record.circle.fill" : "pause.circle")
                .foregroundColor(recorder.active ? Color.red : Color.primary)
                .textSelection(.enabled)
            Form {
                TextField("Participant", text: $recorder.participant)
                TextField("Task / marker label", text: $recorder.taskLabel)
                TextField("Save folder", text: $recorder.output)
                Toggle("Require an eight-channel EEG LSL stream", isOn: $recorder.requireEEG)
                TextField("Exact EEG stream name (blank = only available EEG stream)", text: $recorder.streamName)
                TextField("EEG Python executable (absolute path)", text: $recorder.python)
                Text("Pause when these application bundle IDs are active:").font(.caption)
                TextEditor(text: $recorder.blockedApps).font(.system(.caption, design: .monospaced)).frame(height: 65)
            }.disabled(recorder.hasSession || recorder.busy)
            Text("Main display · up to 15 fps · 60-second video segments · physical key codes · no audio\nPause shortcut: Control + Shift + Command + P. Lock/sleep and detected secure input pause recording. Resume is manual.")
                .font(.caption).foregroundStyle(.secondary)
            Toggle("I consent to recording my screen, keyboard, and selected EEG locally.", isOn: $recorder.consent)
                .disabled(recorder.hasSession || recorder.busy)
            HStack {
                Button("Request permissions") { recorder.requestPermissions() }.disabled(recorder.hasSession || recorder.busy)
                Spacer()
                Button(recorder.active ? "Pause" : recorder.hasSession ? "Resume" : "Start recording") {
                    Task { if recorder.active { await recorder.pause() } else { await recorder.start() } }
                }.disabled(!recorder.consent || recorder.busy)
                Button("End session") { Task { await recorder.finish() } }.disabled(!recorder.hasSession || recorder.busy)
            }
            HStack {
                Button("Mark task event") { recorder.marker() }.disabled(!recorder.active)
                Button("Show saved files") { if let url = recorder.lastDirectory { NSWorkspace.shared.open(url) } }
                    .disabled(recorder.lastDirectory == nil)
            }
            Text("Screen video can contain passwords and private content. App blocking and secure-input detection are best effort; pause before sensitive work. Nothing is uploaded or deleted automatically.")
                .font(.caption).foregroundStyle(.secondary)
        }.padding(24)
        }.frame(minWidth: 620, minHeight: 600)
    }
}
