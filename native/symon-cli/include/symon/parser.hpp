#pragma once

#include <symon/argument.hpp>
#include <symon/option.hpp>

#include <string>
#include <vector>

namespace symon {

struct ParsedCommand {
    std::string command;
    std::vector<Argument> arguments;
    std::vector<Option> options;
    // Every token after the command name, in order and unparsed. Commands
    // that hand arguments on to another program (engine, model, runtime
    // logs) read this instead of the split form above.
    std::vector<std::string> raw;

    bool has_option(const std::string& name) const;
};

class Parser {
public:
    ParsedCommand parse(int argc, char** argv) const;
};

} // namespace symon
