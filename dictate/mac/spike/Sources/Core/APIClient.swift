// Whisper Dictate (macOS spike) — multipart builder and the app client (POST /v1/audio/transcriptions).
// Same wire shape and result classification as dictate_core.post_audio; Bearer only when PASSWORD is set.
import Foundation

enum Multipart {
    static func build(fields: [(String, String)], filename: String, audio: Data,
                      boundary: String = "----whisperdictate" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased())
        -> (boundary: String, body: Data) {
        var body = Data()
        for (name, value) in fields {
            body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".utf8))
        }
        body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\nContent-Type: audio/wav\r\n\r\n".utf8))
        body.append(audio)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        return (boundary, body)
    }
}

struct PostResult: Equatable {
    enum Status: String { case ok, empty, noText = "no_text", unauthorized, httpError = "http_error", unreachable }
    var status: Status
    var reason: String          // ok | empty | no-text | unauthorized | worker-offline | no-endpoint | http-error | unreachable
    var code: Int? = nil
    var text: String = ""
    var message: String = ""
}

struct APIClient {
    var config: DictateConfig
    var timeout: TimeInterval = 180

    func makeRequest(audio: Data, filename: String, translate: Bool, prompt: String = "") -> URLRequest {
        var fields: [(String, String)] = [("model", config.model), ("response_format", "json")]
        if !config.language.isEmpty && config.language != "auto" { fields.append(("language", config.language)) }
        if !prompt.isEmpty { fields.append(("prompt", prompt)) }
        let (boundary, body) = Multipart.build(fields: fields, filename: filename, audio: audio)
        var req = URLRequest(url: URL(string: config.appURL + config.endpoint(translate: translate))!,
                             cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: timeout)
        req.httpMethod = "POST"
        req.httpBody = body
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if !config.password.isEmpty { req.setValue("Bearer \(config.password)", forHTTPHeaderField: "Authorization") }
        return req
    }

    /// Blocking POST (callers run it off the main thread). Never logs the password or the transcript.
    func post(audio: Data, filename: String = "take.wav", translate: Bool = false, prompt: String = "") -> PostResult {
        let req = makeRequest(audio: audio, filename: filename, translate: translate, prompt: prompt)
        let session = URLSession(configuration: .ephemeral)
        defer { session.finishTasksAndInvalidate() }
        let done = DispatchSemaphore(value: 0)
        var result: (Data?, URLResponse?, Error?) = (nil, nil, nil)
        session.dataTask(with: req) { d, r, e in result = (d, r, e); done.signal() }.resume()
        done.wait()
        if let err = result.2 {
            return PostResult(status: .unreachable, reason: "unreachable",
                              message: "cannot reach the app at \(config.appURL) (\(err.localizedDescription)) — is it running? (make status)")
        }
        let code = (result.1 as? HTTPURLResponse)?.statusCode ?? 0
        return Self.classify(code: code, payload: result.0 ?? Data(), translate: translate)
    }

    static func classify(code: Int, payload: Data, translate: Bool) -> PostResult {
        let json = try? JSONSerialization.jsonObject(with: payload) as? [String: Any]
        if code == 200 {
            guard let raw = json?["text"] as? String else {
                return PostResult(status: .noText, reason: "no-text", code: code,
                                  message: "the app's reply had no text (unexpected response)")
            }
            let text = raw.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
            if text.isEmpty {
                return PostResult(status: .empty, reason: "empty", code: code,
                                  message: "nothing was heard — press the key, speak, then press it again")
            }
            return PostResult(status: .ok, reason: "ok", code: code, text: text)
        }
        var detail = ""
        if let err = json?["error"] as? [String: Any] {
            detail = ((err["message"] as? String) ?? (err["code"] as? String) ?? "").trimmingCharacters(in: .whitespaces)
        } else if let err = json?["error"] as? String {
            detail = err
        } else if let d = json?["detail"] as? String {
            detail = d
        }
        switch code {
        case 401:
            return PostResult(status: .unauthorized, reason: "unauthorized", code: code,
                              message: "the app rejected the password — set PASSWORD in \(DictateConfig.defaultPath) (chmod 600)")
        case 503:
            return PostResult(status: .httpError, reason: "worker-offline", code: code,
                              message: "the app has no transcription worker online" + (detail.isEmpty ? "" : " (\(detail))"))
        case 404 where translate, 405 where translate:   // a `where` binds to one pattern only
            return PostResult(status: .httpError, reason: "no-endpoint", code: code,
                              message: "this app build has no /v1/audio/translations yet")
        default:
            return PostResult(status: .httpError, reason: "http-error", code: code,
                              message: "the app returned HTTP \(code)" + (detail.isEmpty ? "" : ": \(detail)"))
        }
    }
}
