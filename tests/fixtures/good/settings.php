<?php
// This file is part of Moodle - https://moodle.org/
// SPDX-License-Identifier: GPL-3.0-or-later

/**
 * Settings.
 *
 * @package    block_good
 * @copyright  2026 Example Author
 * @license    https://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

if ($ADMIN->fulltree) {
    $settings->add(new admin_setting_configtext(
        'block_good/limit',
        get_string('limit', 'block_good'),
        get_string('limit_desc', 'block_good'),
        5,
        PARAM_INT
    ));
}
