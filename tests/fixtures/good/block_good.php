<?php
// This file is part of Moodle - https://moodle.org/
// SPDX-License-Identifier: GPL-3.0-or-later

/**
 * Example block.
 *
 * @package    block_good
 * @copyright  2026 Example Author
 * @license    https://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */
class block_good extends block_base {
    /**
     * Set the title.
     */
    public function init() {
        $this->title = get_string('pluginname', 'block_good');
    }

    /**
     * Render the block.
     *
     * @return stdClass
     */
    public function get_content() {
        global $OUTPUT;
        if ($this->content !== null) {
            return $this->content;
        }
        $this->content = new stdClass();
        $this->content->text = $OUTPUT->render_from_template('block_good/main', []);
        return $this->content;
    }
}
