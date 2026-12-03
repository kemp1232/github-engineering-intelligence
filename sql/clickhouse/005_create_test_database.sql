CREATE DATABASE IF NOT EXISTS github_analytics_test;

CREATE TABLE IF NOT EXISTS
    github_analytics_test.github_events
AS github_analytics.github_events;

CREATE TABLE IF NOT EXISTS
    github_analytics_test.github_events_staging
AS github_analytics.github_events_staging;