#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <commdlg.h>
#include <shlobj.h>
#include <shellapi.h>
#include <filesystem>
#include <string>
#include <vector>
#include <fstream>
#include <iterator>

namespace fs = std::filesystem;

static fs::path root;
static fs::path logPath;
static HANDLE child = nullptr;
static HWND gamePath, unityPath, results, status;
static HFONT font;
static bool smoke = false;
static int activeCommand = 0;

enum { Scan=101, BrowseGame, Check, BrowseUnity, Plan, Fetch, Fixture, Verify, Logs, Cancel, Finalize };

static std::wstring quote(const std::wstring &value) {
    std::wstring out = L"\"";
    size_t slashes = 0;
    for (wchar_t ch : value) {
        if (ch == L'\\') { ++slashes; continue; }
        out.append(ch == L'"' ? 2 * slashes + 1 : slashes, L'\\');
        out.push_back(ch);
        slashes = 0;
    }
    out.append(2 * slashes, L'\\');
    return out + L"\"";
}

static std::wstring text(HWND control) {
    int size = GetWindowTextLengthW(control);
    std::wstring value(size + 1, L'\0');
    GetWindowTextW(control, value.data(), size + 1);
    value.resize(size);
    return value;
}

static std::wstring fileDialog(HWND owner, const wchar_t *filter, bool save = false) {
    std::wstring name(32768, L'\0');
    OPENFILENAMEW request{sizeof(request)};
    request.hwndOwner = owner;
    request.lpstrFilter = filter;
    request.lpstrFile = name.data();
    request.nMaxFile = static_cast<DWORD>(name.size());
    request.Flags = OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR |
                    (save ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST);
    if (save) request.lpstrDefExt = L"ipa";
    if (!(save ? GetSaveFileNameW(&request) : GetOpenFileNameW(&request))) return {};
    name.resize(wcslen(name.c_str()));
    return name;
}

static void browseGame(HWND owner) {
    BROWSEINFOW info{};
    info.hwndOwner = owner;
    info.lpszTitle = L"Select the Schedule I game folder";
    info.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
    PIDLIST_ABSOLUTE id = SHBrowseForFolderW(&info);
    if (!id) return;
    wchar_t path[MAX_PATH];
    if (SHGetPathFromIDListW(id, path)) SetWindowTextW(gamePath, path);
    CoTaskMemFree(id);
}

static void loadLog() {
    std::error_code error;
    auto length = fs::file_size(logPath, error);
    if (error) return;
    std::ifstream input(logPath, std::ios::binary);
    if (!input) return;
    constexpr uintmax_t limit = 128 * 1024;
    if (length > limit) input.seekg(static_cast<std::streamoff>(length - limit));
    std::string bytes((std::istreambuf_iterator<char>(input)), {});
    if (bytes.empty()) return;
    int count = MultiByteToWideChar(CP_UTF8, 0, bytes.data(), static_cast<int>(bytes.size()), nullptr, 0);
    std::wstring decoded(count, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, bytes.data(), static_cast<int>(bytes.size()), decoded.data(), count);
    std::wstring lines;
    for (size_t i = 0; i < decoded.size(); ++i) {
        if (decoded[i] == L'\n' && (i == 0 || decoded[i - 1] != L'\r')) lines += L'\r';
        lines += decoded[i];
    }
    SetWindowTextW(results, lines.c_str());
    SendMessageW(results, EM_SETSEL, static_cast<WPARAM>(-1), 0);
    SendMessageW(results, EM_SCROLLCARET, 0, 0);
}

static bool launch(HWND window, const std::vector<std::wstring> &args, int action) {
    if (child) {
        SetWindowTextW(status, L"An operation is already running.");
        return false;
    }
    std::error_code error;
    fs::create_directories(root / L"Logs", error);
    if (error) {
        SetWindowTextW(status, L"Unable to write Logs. Extract the ZIP to a writable folder.");
        return false;
    }
    logPath = root / L"Logs" / (L"operation-" + std::to_wstring(GetCurrentProcessId()) +
                               L"-" + std::to_wstring(GetTickCount64()) + L".log");
    SECURITY_ATTRIBUTES security{sizeof(security), nullptr, TRUE};
    HANDLE output = CreateFileW(logPath.c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                &security, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (output == INVALID_HANDLE_VALUE) {
        SetWindowTextW(status, L"Unable to create a diagnostic log.");
        return false;
    }
    HANDLE input = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                               &security, OPEN_EXISTING, 0, nullptr);
    if (input == INVALID_HANDLE_VALUE) {
        CloseHandle(output);
        SetWindowTextW(status, L"Unable to open child process input.");
        return false;
    }
    const auto python = root / L"Runtime" / L"python.exe";
    std::wstring command = quote(python) + L" -B -X utf8 -u -m schedule_ios";
    for (auto &arg : args) command += L" " + quote(arg);
    STARTUPINFOW startup{sizeof(startup)};
    startup.dwFlags = STARTF_USESTDHANDLES;
    startup.hStdOutput = startup.hStdError = output;
    startup.hStdInput = input;
    PROCESS_INFORMATION process{};
    BOOL started = CreateProcessW(python.c_str(), command.data(), nullptr, nullptr, TRUE,
                                  CREATE_NO_WINDOW, nullptr, root.c_str(), &startup, &process);
    CloseHandle(output);
    CloseHandle(input);
    if (!started) {
        SetWindowTextW(status, L"Unable to start the runtime. Extract the complete ZIP.");
        return false;
    }
    child = process.hProcess;
    activeCommand = action;
    CloseHandle(process.hThread);
    SetWindowTextW(results, L"");
    SetWindowTextW(status, L"Running. Output is written to Logs.");
    EnableWindow(GetDlgItem(window, Cancel), action == Fetch);
    SetTimer(window, 1, 300, nullptr);
    return true;
}

static HWND add(HWND parent, const wchar_t *type, const wchar_t *label,
                DWORD flags, int x, int y, int w, int h, int id = 0) {
    HWND control = CreateWindowExW(0, type, label, WS_CHILD | WS_VISIBLE | flags,
                          x, y, w, h, parent, reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)),
                          GetModuleHandleW(nullptr), nullptr);
    SendMessageW(control, WM_SETFONT, reinterpret_cast<WPARAM>(font), TRUE);
    return control;
}

static LRESULT CALLBACK windowProc(HWND window, UINT message, WPARAM wParam, LPARAM lParam) {
    if (message == WM_CREATE) {
        font = static_cast<HFONT>(GetStockObject(DEFAULT_GUI_FONT));
        add(window, L"STATIC", L"Schedule iOS   |   Windows Alpha Preview", 0, 16, 14, 700, 22);
        add(window, L"STATIC", L"Steam checks and local IPA finalization are available. Retail conversion is unavailable.", 0, 16, 42, 700, 22);
        add(window, L"STATIC", L"Schedule I folder", 0, 16, 78, 170, 20);
        gamePath = add(window, L"EDIT", L"", WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL, 16, 101, 565, 27);
        add(window, L"BUTTON", L"Browse", WS_TABSTOP, 591, 101, 94, 27, BrowseGame);
        add(window, L"BUTTON", L"Detect Steam", WS_TABSTOP, 16, 137, 125, 29, Scan);
        add(window, L"BUTTON", L"Check game folder", WS_TABSTOP, 151, 137, 150, 29, Check);
        add(window, L"STATIC", L"Optional Unity Editor for developer diagnostics", 0, 16, 183, 310, 20);
        unityPath = add(window, L"EDIT", L"", WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL, 16, 206, 565, 27);
        add(window, L"BUTTON", L"Browse", WS_TABSTOP, 591, 206, 94, 27, BrowseUnity);
        add(window, L"BUTTON", L"Plan dependencies", WS_TABSTOP, 16, 244, 140, 29, Plan);
        add(window, L"BUTTON", L"Download installers", WS_TABSTOP, 166, 244, 140, 29, Fetch);
        add(window, L"BUTTON", L"Export test scene", WS_TABSTOP, 316, 244, 140, 29, Fixture);
        add(window, L"BUTTON", L"Verify IPA", WS_TABSTOP, 466, 244, 95, 29, Verify);
        add(window, L"BUTTON", L"Open Logs", WS_TABSTOP, 571, 244, 114, 29, Logs);
        add(window, L"BUTTON", L"Finalize local IPA...", WS_TABSTOP, 16, 282, 155, 29, Finalize);
        add(window, L"STATIC", L"Adds the memory entitlement request before sideloader signing.", 0, 181, 289, 495, 21);
        status = add(window, L"STATIC", L"Ready", 0, 16, 329, 525, 22);
        EnableWindow(add(window, L"BUTTON", L"Cancel download", WS_TABSTOP, 551, 322, 134, 30, Cancel), FALSE);
        results = add(window, L"EDIT", L"", WS_BORDER | WS_VSCROLL | WS_TABSTOP | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL,
                      16, 362, 669, 215);
        SendMessageW(results, EM_SETLIMITTEXT, 256 * 1024, 0);
        if (smoke && !launch(window, {L"--version"}, 0)) PostQuitMessage(3);
        return 0;
    }
    if (message == WM_COMMAND && HIWORD(wParam) == BN_CLICKED) {
        auto action = LOWORD(wParam);
        if (action == Scan) launch(window, {L"scan", L"--first-path"}, action);
        if (action == BrowseGame) browseGame(window);
        if (action == Check) {
            auto selected = text(gamePath);
            if (selected.empty()) SetWindowTextW(status, L"Choose a game folder first.");
            else launch(window, {L"check", selected}, action);
        }
        if (action == BrowseUnity) {
            auto selected = fileDialog(window, L"Unity Editor\0Unity.exe\0Executables\0*.exe\0");
            if (!selected.empty()) SetWindowTextW(unityPath, selected.c_str());
        }
        if (action == Plan || action == Fetch || action == Fixture) {
            std::vector<std::wstring> args;
            if (action == Fixture) args = {L"export-fixture"};
            else args = {L"dependencies", action == Plan ? L"plan" : L"fetch"};
            args.insert(args.end(), {L"--root", root.wstring()});
            auto selected = text(unityPath);
            if (!selected.empty()) args.insert(args.end(), {L"--unity-editor", selected});
            if (action != Fetch || MessageBoxW(window, L"Download required Unity installers from Unity? A fresh setup can download 4.29 GB.",
                                                    L"Schedule iOS", MB_OKCANCEL | MB_ICONQUESTION) == IDOK)
                launch(window, args, action);
        }
        if (action == Verify) {
            auto selected = fileDialog(window, L"iOS IPA\0*.ipa\0");
            if (!selected.empty()) launch(window, {L"verify-ipa", selected}, action);
        }
        if (action == Finalize) {
            auto input = fileDialog(window, L"Unsigned iOS IPA\0*.ipa\0");
            if (!input.empty()) {
                auto output = fileDialog(window, L"New iOS IPA\0*.ipa\0", true);
                if (!output.empty()) launch(window, {L"finalize-ipa", input, output}, action);
            }
        }
        if (action == Logs) {
            std::error_code error;
            fs::create_directories(root / L"Logs", error);
            if (!error) ShellExecuteW(window, L"open", (root / L"Logs").c_str(), nullptr, nullptr, SW_SHOWNORMAL);
        }
        if (action == Cancel && child && activeCommand == Fetch) TerminateProcess(child, 130);
        return 0;
    }
    if (message == WM_TIMER && child) {
        DWORD exitCode = 1;
        if (WaitForSingleObject(child, 0) == WAIT_TIMEOUT) return 0;
        GetExitCodeProcess(child, &exitCode);
        CloseHandle(child);
        child = nullptr;
        KillTimer(window, 1);
        loadLog();
        if (exitCode == 0 && activeCommand == Scan) {
            auto detected = text(results);
            auto newline = detected.find_first_of(L"\r\n");
            if (newline != std::wstring::npos) detected.erase(newline);
            SetWindowTextW(gamePath, detected.c_str());
        }
        EnableWindow(GetDlgItem(window, Cancel), FALSE);
        SetWindowTextW(status, exitCode == 0 ? L"Complete."
            : exitCode == 2 && activeCommand == Check ? L"Game fingerprint reported. Conversion remains unavailable."
            : exitCode == 130 ? L"Download canceled. A retry can resume."
            : L"Operation failed. See diagnostic output.");
        if (smoke) PostQuitMessage(static_cast<int>(exitCode));
        return 0;
    }
    if (message == WM_CLOSE && child) {
        SetWindowTextW(status, L"Wait for the operation to finish or cancel the download.");
        return 0;
    }
    if (message == WM_DESTROY) { PostQuitMessage(0); return 0; }
    return DefWindowProcW(window, message, wParam, lParam);
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR args, int show) {
    std::wstring exe(32768, L'\0');
    DWORD count = GetModuleFileNameW(nullptr, exe.data(), static_cast<DWORD>(exe.size()));
    if (!count || count >= exe.size()) return 2;
    exe.resize(count);
    root = fs::path(exe).parent_path();
    smoke = std::wstring(args) == L"--smoke-ui";
    OleInitialize(nullptr);
    WNDCLASSW klass{};
    klass.lpfnWndProc = windowProc;
    klass.hInstance = instance;
    klass.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    klass.hbrBackground = reinterpret_cast<HBRUSH>(COLOR_WINDOW + 1);
    klass.lpszClassName = L"ScheduleIOSAlpha";
    if (!RegisterClassW(&klass)) return 2;
    HWND window = CreateWindowExW(WS_EX_CONTROLPARENT, klass.lpszClassName, L"Schedule iOS | R62 Development Preview",
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
        CW_USEDEFAULT, CW_USEDEFAULT, 722, 632, nullptr, nullptr, instance, nullptr);
    if (!window) return 2;
    if (!smoke) ShowWindow(window, show);
    MSG msg{};
    int result;
    while ((result = GetMessageW(&msg, nullptr, 0, 0)) > 0) {
        if (!IsDialogMessageW(window, &msg)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    OleUninitialize();
    return result < 0 ? 2 : static_cast<int>(msg.wParam);
}
