#include <symon/app.hpp>
#include <symon/exit_code.hpp>
#include <symon/health.hpp>
#include <symon/output.hpp>
#include <symon/parser.hpp>

#include <iostream>

namespace symon {

int App::run(int argc, char** argv)
{
    Output output(std::cout, std::cerr);
    const auto parsed = Parser{}.parse(argc, argv);
    if (argc <= 1 || parsed.command == "--help" || parsed.command == "-h") {
        output.line("Symon CLI 0.5.0 (Studio health target)");
        output.line("  symon version");
        output.line("  symon health [--base-url=http://127.0.0.1:PORT] [--timeout=S]"
                    " [--max-retries=N] [--json]");
        return static_cast<int>(ExitCode::success);
    }
    if (parsed.command == "version" || parsed.command == "--version" || parsed.command == "-v") {
        output.line("symon 0.5.0");
        return static_cast<int>(ExitCode::success);
    }
    if (parsed.command == "health") {
        return health_command(parsed, output);
    }
    output.error("Unknown command: " + parsed.command);
    return static_cast<int>(ExitCode::command_not_found);
}

} // namespace symon
