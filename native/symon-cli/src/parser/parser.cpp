#include <symon/parser.hpp>

#include <string>

namespace symon {

bool ParsedCommand::has_option(const std::string& name) const
{
    for (const auto& option : options) {
        if (option.name == name) {
            return true;
        }
    }
    return false;
}

ParsedCommand Parser::parse(int argc, char** argv) const
{
    ParsedCommand parsed;

    if (argc < 2) {
        return parsed;
    }

    parsed.command = argv[1];

    for (int i = 2; i < argc; ++i) {
        std::string token = argv[i];
        parsed.raw.push_back(token);

        if (token.rfind("--", 0) == 0) {
            token.erase(0, 2);

            const auto equals = token.find('=');

            if (equals == std::string::npos) {
                parsed.options.push_back(Option{
                    .name = token,
                    .value = std::nullopt
                });
            } else {
                parsed.options.push_back(Option{
                    .name = token.substr(0, equals),
                    .value = token.substr(equals + 1)
                });
            }

            continue;
        }

        parsed.arguments.push_back(Argument{
            .name = std::to_string(parsed.arguments.size()),
            .value = std::move(token)
        });
    }

    return parsed;
}

} // namespace symon
