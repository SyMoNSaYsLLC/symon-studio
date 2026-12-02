#include <symon/health.hpp>

#include <windows.h>
#include <winhttp.h>

#include <array>
#include <memory>

namespace symon::http {
namespace {

using InternetHandle = std::unique_ptr<void, decltype(&WinHttpCloseHandle)>;
constexpr std::size_t max_health_body = 64 * 1024;

std::string failure(const char* operation, DWORD code)
{
    return std::string(operation) + (code == ERROR_WINHTTP_TIMEOUT ? " timed out" : " failed")
        + " (WinHTTP " + std::to_string(code) + ")";
}

void require(BOOL result, const char* operation)
{
    if (!result) {
        throw std::runtime_error(failure(operation, GetLastError()));
    }
}

InternetHandle handle(HINTERNET value, const char* operation)
{
    require(value != nullptr, operation);
    return {value, WinHttpCloseHandle};
}

} // namespace

HealthResponse get_health(unsigned short port, int timeout_ms)
{
    const auto session = handle(WinHttpOpen(L"symon/0.5.0", WINHTTP_ACCESS_TYPE_NO_PROXY,
                                            WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0),
                                "Open HTTP session");
    require(WinHttpSetTimeouts(session.get(), timeout_ms, timeout_ms, timeout_ms, timeout_ms),
            "Set HTTP timeouts");
    const auto connection = handle(WinHttpConnect(session.get(), L"127.0.0.1", port, 0),
                                   "Prepare loopback connection");
    const wchar_t* accept[] = {L"application/json", nullptr};
    const auto request = handle(WinHttpOpenRequest(connection.get(), L"GET", L"/health", nullptr,
                                                  WINHTTP_NO_REFERER, accept, 0),
                                "Prepare GET /health");
    DWORD features = WINHTTP_DISABLE_AUTHENTICATION | WINHTTP_DISABLE_COOKIES | WINHTTP_DISABLE_REDIRECTS;
    require(WinHttpSetOption(request.get(), WINHTTP_OPTION_DISABLE_FEATURE, &features, sizeof(features)),
            "Apply direct-request options");
    const auto host_header = L"Host: 127.0.0.1:" + std::to_wstring(port) + L"\r\n";
    require(WinHttpAddRequestHeaders(request.get(), host_header.c_str(),
                                     static_cast<DWORD>(host_header.size()), WINHTTP_ADDREQ_FLAG_REPLACE
                                     | WINHTTP_ADDREQ_FLAG_ADD),
            "Set loopback Host header");
    if (!WinHttpSendRequest(request.get(), WINHTTP_NO_ADDITIONAL_HEADERS, 0,
                            WINHTTP_NO_REQUEST_DATA, 0, 0, 0)) {
        const DWORD code = GetLastError();
        if (code == ERROR_WINHTTP_CANNOT_CONNECT) {
            throw ConnectError("could not connect to 127.0.0.1:" + std::to_string(port)
                               + " (WinHTTP " + std::to_string(code) + ")");
        }
        throw std::runtime_error(failure("Send GET /health", code));
    }
    require(WinHttpReceiveResponse(request.get(), nullptr), "Receive /health response");
    HealthResponse response{};
    DWORD status_size = sizeof(response.status);
    require(WinHttpQueryHeaders(request.get(), WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                                WINHTTP_HEADER_NAME_BY_INDEX, &response.status, &status_size,
                                WINHTTP_NO_HEADER_INDEX),
            "Read /health status");
    std::array<char, 4096> chunk;
    for (;;) {
        DWORD got = 0;
        require(WinHttpReadData(request.get(), chunk.data(), static_cast<DWORD>(chunk.size()), &got),
                "Read /health body");
        if (got == 0) {
            return response;
        }
        if (response.body.size() + got > max_health_body) {
            throw std::runtime_error("response exceeds the 64 KiB health limit");
        }
        response.body.append(chunk.data(), got);
    }
}

} // namespace symon::http
